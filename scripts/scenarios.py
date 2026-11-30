"""Assumption-driven policy, operations, and financial scenarios."""
import random


def refinery(rng):
    capacity, utilisation, outage = rng.randint(80, 380), rng.randint(78, 96), rng.randint(4, 23)
    yield_pct, days = rng.randint(24, 42), rng.randint(3, 28)
    lost = capacity * outage / 100 * yield_pct / 100 * days
    return (
        f"假设炼厂产能为 {capacity} 千桶原油/日，当前利用率 {utilisation}%，"
        f"停工让利用率下降 {outage} 个百分点，馏分油收率为 {yield_pct}%，持续 {days} 天。估算损失并解释库存渠道。",
        f"加工量每日少 {capacity}×{outage}/100 千桶原油。乘馏分油收率和天数，馏分油损失 {lost:.2f} 千桶。"
        "若进口、调拨和需求维持，缺口由库存吸收。考察可用库存及复产日期可判断压力持续时间。",
        {"output_loss_thousand_bbl": round(lost, 2)},
    )


def export_cap(rng):
    exports, cut, replacements, days = rng.randint(300, 1800), rng.randint(10, 50), rng.randint(15, 95), rng.randint(7, 90)
    lost = exports * cut / 100 * (1 - replacements / 100)
    return (
        f"出口国原日出口 {exports} 千桶柴油。政策削减 {cut}%，其余供货商补回削减量的 {replacements}%，"
        f"限制维持 {days} 天。计算进口市场日缺口、累计缺口和进一步判断价格所需的数据。",
        f"净缺口为 {exports}×{cut}/100×(1−{replacements}/100) = {lost:.2f} 千桶/日，"
        f"累计 {lost * days:.2f} 千桶。库存覆盖周数、买方可替代性以及运到成本决定价格响应。",
        {"daily_gap_thousand_bbl": round(lost, 2), "total_gap_thousand_bbl": round(lost * days, 2)},
    )


def elastic_market(rng):
    price, shock = rng.randint(50, 140), rng.randint(1, 8)
    supply, demand = rng.randint(10, 48) / 100, rng.randint(10, 52) / 100
    change = shock / (supply + demand)
    return (
        f"某原油市场起始价 {price} 美元/桶。假设小冲击线性近似，供给量在原价下外生下降 {shock}%，"
        f"供给价格弹性 {supply:.2f}，需求价格弹性 −{demand:.2f}。估算均衡响应并解释弹性的作用。",
        f"价格需要同时抑制需求和补回供给，涨幅约 {shock}/({supply:.2f}+{demand:.2f}) = {change:.2f}%，"
        f"情景价格 {price*(1+change/100):.2f} 美元/桶。弹性越低，给定供给冲击所需的价格调整越大。",
        {"change_pct": round(change, 2), "price_usd_bbl": round(price*(1+change/100), 2)},
    )


def inventory(rng):
    stock, floor, gap, release = rng.randint(1400, 3000), rng.randint(400, 1000), rng.randint(60, 150), rng.randint(15, 85)
    remaining = max(0, gap - release)
    coverage = (stock - floor) / remaining if remaining else None
    return (
        f"初始库存 {stock} 千桶，最低运营库存 {floor} 千桶，日供需缺口 {gap} 千桶。"
        f"假设另有战略储备每日投放 {release} 千桶，期间稳定。评估运营库存覆盖时间及后续约束。",
        (f"运营库存每日消耗 {remaining} 千桶，可动用 {stock-floor} 千桶，覆盖 {coverage:.2f} 天。"
         if remaining else "储备投放覆盖全部缺口，按给定速率，运营库存维持在最低水平以上。")
        + "实际调度需检查储备的持续性、成品规格和运输能力。",
        {"net_draw_thousand_bbl_day": remaining, "coverage_days": round(coverage, 2) if remaining else None},
    )


def gas_to_power(rng):
    gas1, gas2, heat = rng.randint(200, 490)/100, rng.randint(500, 900)/100, rng.randint(64, 119)/10
    emissions, levy = rng.randint(30, 65)/100, rng.randint(10, 120)
    gas_delta, carbon_delta = (gas2 - gas1)*heat, emissions*levy
    return (
        f"燃气机组热耗 {heat:.1f} MMBtu/MWh。燃料价从 {gas1:.2f} 涨到 {gas2:.2f} 美元/MMBtu，"
        f"同时新增碳价 {levy} 美元/吨，排放强度 {emissions:.2f} 吨/MWh。计算边际成本增量并解释电价传导条件。",
        f"燃料项增加 {gas_delta:.2f} 美元/MWh，碳项增加 {carbon_delta:.2f} 美元/MWh，合计 "
        f"{gas_delta+carbon_delta:.2f} 美元/MWh。该机组处于边际、网络约束与其他机组成本不变时，"
        "这项成本变化才可直接用于解释出清价变化。",
        {"cost_change_usd_mwh": round(gas_delta+carbon_delta, 2)},
    )


def fx_pass_through(rng):
    price, fx0, fx1, freight = rng.randint(55, 160), rng.randint(610, 695)/100, rng.randint(700, 765)/100, rng.randint(2, 12)
    cost = (price + freight)*fx1
    delta = (price + freight)*(fx1-fx0)
    return (
        f"原油美元报价 {price} 美元/桶，美元运费 {freight} 美元/桶，人民币兑美元报价从"
        f"每美元 {fx0:.2f} 元变为 {fx1:.2f} 元。其余成本不变。换算新到岸成本和增量，并区分汇率与商品冲击。",
        f"美元价与运费合计 {price+freight} 美元/桶，新到岸价 {cost:.2f} 元/桶，增加 {delta:.2f} 元/桶。"
        "美元商品报价未变，此变化来自人民币每美元的换算成本上升。",
        {"landed_cny_bbl": round(cost, 2), "change_cny_bbl": round(delta, 2)},
    )


def crack_spread(rng):
    crude = rng.randint(47, 105)
    gasoline, diesel, outage = rng.randint(140, 340)/100, rng.randint(185, 430)/100, rng.randint(5, 39)/100
    spread = (42*(2*gasoline+diesel) - 3*crude)/3
    delta = 42*outage/3
    return (
        f"假设 3:2:1 裂解价差：原油 {crude} 美元/桶、汽油 {gasoline:.2f} 美元/加仑、"
        f"馏分油 {diesel:.2f} 美元/加仑。柴油供应收缩让馏分油价涨 {outage:.2f} 美元/加仑，其他报价不变。"
        "比较两种价差，并解释对炼厂的含义。",
        f"将成品报价乘 42 换成美元/桶。每桶原油的价差为 (42×(2×汽油价+馏分油价)−3×原油价)/3，"
        f"从 {spread:.2f} 升至 {spread+delta:.2f} 美元/桶。它衡量该产出组合的毛价差，"
        "运行成本、地区基差和实际收率仍影响炼厂利润。",
        {"spread_before_usd_bbl": round(spread, 2), "spread_after_usd_bbl": round(spread+delta, 2)},
    )


def basis_hedge(rng):
    volume = rng.randint(30, 800)
    spot, future, hedge = rng.randint(20, 85)/100, rng.randint(8, 65)/100, rng.choice([50, 65, 75, 85, 100])
    physical, gain = volume*spot, volume*hedge/100*future
    return (
        f"假设燃料采购量 {volume} 千加仑；等价单位的多头期货覆盖 {hedge}% 采购量。"
        f"本期本地现货上涨 {spot:.2f} 美元/加仑，期货上涨 {future:.2f} 美元/加仑。"
        "忽略费用及保证金利息，计算净成本变化并解释基差风险。",
        f"现货多付 {physical:.2f} 千美元，期货多头盈利 {gain:.2f} 千美元，净成本变化 "
        f"{physical-gain:.2f} 千美元。成本变化含未对冲数量的现货敞口，以及对冲数量上现货和期货价格变化之差。",
        {"net_cost_change_thousand_usd": round(physical-gain, 2)},
    )


def storage_carry(rng):
    spot, futures = rng.randint(48, 107), rng.randint(54, 125)
    months, rate, storage = rng.randint(2, 9), rng.randint(3, 12), rng.randint(20, 90)/100
    cost = spot * rate / 100 * months / 12 + storage * months
    net = futures - spot - cost
    return (
        f"现货 {spot} 美元/桶，{months} 个月远期 {futures} 美元/桶，年化单利 {rate}%，"
        f"仓储每月 {storage:.2f} 美元/桶。假设可锁定交收且费用仅含融资和仓储，分析库存套利毛收益。",
        f"每桶持有成本 {cost:.2f} 美元，锁定的净收益 {futures}−{spot}−{cost:.2f} = {net:.2f} 美元/桶。"
        + ("给定成本下收益为正，需验证可用库容和交收规格。" if net > 0 else "给定成本下得不到正净收益。"),
        {"carry_cost_usd_bbl": round(cost, 2), "net_usd_bbl": round(net, 2)},
    )


def relative_routes(rng):
    shipment = rng.randint(45, 190)
    normal_days, extra = rng.randint(7, 19), rng.randint(2, 25)
    vessel = rng.randint(22, 89)
    added = extra*vessel/shipment
    return (
        f"柴油船载 {shipment} 千桶，原路线 {normal_days} 天。改道多耗 {extra} 天，"
        f"船舶运行成本 {vessel} 千美元/日。假设其他费用不变，算到港延迟和每桶运费增加，并解释区域影响。",
        f"到港时间由 {normal_days} 天增至 {normal_days+extra} 天，每桶增加 {extra}×{vessel}/{shipment}"
        f" = {added:.2f} 美元。短期到货变慢压低进口地区的可用库存，增加进口平价和地区价差。",
        {"arrival_days": normal_days+extra, "freight_increase_usd_bbl": round(added, 2)},
    )


def margin(rng):
    contracts, size = rng.randint(4, 44), rng.choice([100, 500, 1000])
    drop, initial, maintenance = rng.randint(20, 480)/100, rng.randint(9, 16), rng.randint(5, 8)
    loss = contracts * size * drop
    ending = contracts*size*initial - loss
    call = contracts*size*initial-ending if ending < contracts*size*maintenance else 0
    return (
        f"虚拟原油期货多头 {contracts} 手，每手 {size} 桶。价格跌 {drop:.2f} 美元/桶，"
        f"初始、维持保证金分别为每桶 {initial}、{maintenance} 美元。假设跌破维持线须补到初始额。"
        "计算损失、追加额，并说明现金流含义。",
        f"盯市损失 {loss:,.2f} 美元，账面保证金余额 {ending:,.2f} 美元，追加额 {call:,.2f} 美元。"
        "风险控制应同时检查盯市现金流、剩余保证金缓冲和追加时点。",
        {"mark_to_market_loss_usd": round(loss, 2), "margin_call_usd": round(call, 2)},
    )


def weather_gas(rng):
    normal, shock, slope = rng.randint(15, 48), rng.randint(2, 18), rng.randint(25, 99)/100
    incremental = shock * slope
    spare = rng.randint(10, 130)/10
    excess = max(0, incremental-spare)
    return (
        f"某地基准供暖度日 {normal}，寒潮高出 {shock}。假设边际用气为每增加 1 个度日用气 "
        f"{slope:.2f} Bcf，额外可用供气与调库能力为 {spare:.1f} Bcf。计算峰值缺口并分析交易关注点。",
        f"用气增加 {incremental:.2f} Bcf，与缓冲比较后剩余缺口 {excess:.2f} Bcf。"
        "可用管输与储气的地区分布决定哪一市场先承压，后续可跟踪天气预报及流量。",
        {"demand_change_bcf": round(incremental, 2), "uncovered_bcf": round(excess, 2)},
    )


FAMILIES = (refinery, export_cap, elastic_market, inventory, gas_to_power, fx_pass_through,
            crack_spread, basis_hedge, storage_carry, relative_routes, margin, weather_gas)


def generate(seed):
    rng = random.Random(seed)
    for function in FAMILIES:
        seen = set()
        for split, limit in (("train", 900), ("validation", 125), ("test", 225)):
            count = 0
            while count < limit:
                question, answer, target = function(rng)
                if question in seen:
                    continue
                seen.add(question)
                count += 1
                yield split, function.__name__, "假设情景。"+question, answer, target
