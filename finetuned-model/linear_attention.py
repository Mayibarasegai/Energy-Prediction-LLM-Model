"""Batched evaluation of Qwen3.5's PyTorch Gated DeltaNet recurrence.

The chunk recurrence follows Hugging Face Transformers' Qwen3.5 implementation
(Apache-2.0). The within-chunk triangular recurrence is evaluated as a solve.
"""
import torch
from torch.nn import functional as F
from transformers.models.qwen3_5.modeling_qwen3_5 import l2norm


def chunk_delta(query, key, value, g, beta, chunk_size=64, initial_state=None,
                output_final_state=False, use_qk_l2norm_in_kernel=False):
    dtype = query.dtype
    if use_qk_l2norm_in_kernel:
        query, key = l2norm(query, dim=-1, eps=1e-6), l2norm(key, dim=-1, eps=1e-6)
    query, key, value, beta, g = [t.transpose(1, 2).contiguous().float() for t in (query, key, value, beta, g)]
    batch, heads, length, key_dim = key.shape
    value_dim = value.size(-1)
    pad = (-length) % chunk_size
    query, key, value = (F.pad(t, (0, 0, 0, pad)) for t in (query, key, value))
    query = query / (key_dim ** 0.5)
    beta, g = F.pad(beta, (0, pad)), F.pad(g, (0, pad))
    weighted_key, weighted_value = key * beta.unsqueeze(-1), value * beta.unsqueeze(-1)
    query, key, weighted_key, weighted_value = (
        t.reshape(batch, heads, -1, chunk_size, t.size(-1)) for t in (query, key, weighted_key, weighted_value)
    )
    g = g.reshape(batch, heads, -1, chunk_size).cumsum(dim=-1)
    decay = (g.unsqueeze(-1) - g.unsqueeze(-2)).tril().exp().tril()
    causal = torch.ones(chunk_size, chunk_size, device=key.device, dtype=torch.bool)
    lower = ((weighted_key @ key.transpose(-1, -2)) * decay).masked_fill(causal.triu(0), 0)
    rhs = torch.cat((weighted_value, weighted_key * g.exp().unsqueeze(-1)), dim=-1)
    solved = torch.linalg.solve_triangular(lower, rhs, upper=False, unitriangular=True)
    values, decayed_key = solved.split((value_dim, key_dim), dim=-1)
    state = values.new_zeros(batch, heads, key_dim, value_dim) if initial_state is None else initial_state.to(values)
    outputs = []
    upper = causal.triu(1)
    for i in range(values.size(2)):
        q, k, v = query[:, :, i], key[:, :, i], values[:, :, i]
        local = ((q @ k.transpose(-1, -2)) * decay[:, :, i]).masked_fill(upper, 0)
        residual = v - decayed_key[:, :, i] @ state
        gate = g[:, :, i]
        outputs.append((q * gate.exp().unsqueeze(-1)) @ state + local @ residual)
        last = gate[..., -1:]
        state = state * last.exp().unsqueeze(-1) + (
            k * (last - gate).exp().unsqueeze(-1)
        ).transpose(-1, -2) @ residual
    result = torch.cat(outputs, dim=-2)[..., :length, :].transpose(1, 2).contiguous().to(dtype)
    return result, state if output_final_state else None
