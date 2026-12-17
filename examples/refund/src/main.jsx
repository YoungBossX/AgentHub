import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { availableActions } from "./actions";
import { money, parseCents } from "./amount";
import "./style.css";

const states = { approved: "已退款", rejected: "已驳回", pending: "待审核" };
const drawings = {
  "无线降噪耳机": "M3 15v-3a9 9 0 0 1 18 0v3 M3 14h5v7H6a3 3 0 0 1-3-3z M21 14h-5v7h2a3 3 0 0 0 3-3z",
  "机械键盘": "M2 6h20v13H2z M6 10h.2m3.8 0h.2m3.8 0h.2m3.8 0h.2 M8 15h8",
  "便携蓝牙音箱": "M5 2h14v20H5z M11 6h2 M8 14a4 4 0 1 0 8 0a4 4 0 1 0-8 0",
  "桌面阅读灯": "M4 12l4-9h8l4 9z M12 12v9m-5 0h10 M17 12v4",
};

function status(order) {
  const latest = order.records[0]?.status;
  if (latest === "approved" && order.remaining) return "部分退款";
  return states[latest] || "已支付";
}

function Detail({ order, role, refresh }) {
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("退差价");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const latest = order.records[0];
  const pending = latest?.status === "pending";
  const actions = availableActions(role, pending, order.remaining);
  const cents = parseCents(amount);
  const invalid = !cents || cents > order.remaining;

  async function submit(action) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/orders/" + order.id + "/refunds", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role, action, version: order.version, key,
          ...(action === "apply" ? { reason, cents } : {}) }),
      });
      if (!response.ok) {
        const { detail } = await response.json();
        setError(typeof detail === "string" ? detail : "请检查申请信息");
      } else {
        refresh(await response.json());
      }
    } catch {
      setError("未收到结果，请刷新确认订单状态");
    } finally {
      setBusy(false);
    }
  }

  return <section className="detail">
    <div className="row">
      <h2>{order.product}</h2><span className="mono">{order.id}</span>
    </div>
    <div className="totals">
      {[["实付金额", order.paid], ["累计已退", order.refunded], ["剩余可退", order.remaining]].map(
        ([name, value]) => <div key={name}>{name}<strong>{money(value)}</strong></div>
      )}
    </div>
    <div aria-live="polite">
      {latest && <div className={"result " + latest.status}>
        <div className="row"><b>{pending ? "等待财务审核" : latest.status === "approved" ? "模拟退款成功" : "申请已驳回"}</b>
          <strong>{money(latest.cents)}</strong></div>
        <div className="meta">{latest.id}　·　{latest.reason}</div>
        <div className="steps">
          <span>提交申请</span><i/><span>{pending ? "财务审核" : latest.status === "approved" ? "审核通过" : "审核驳回"}</span>
          <i/><span>{latest.status === "rejected" ? "金额不变" : "模拟到账"}</span>
        </div>
      </div>}
      {pending && !actions.review && <p>该订单已有申请，暂不能重复提交。切换到「财务」审核。</p>}
      {actions.review && <div className="row">
        <button disabled={busy} onClick={() => submit("reject")}>驳回申请</button>
        <button disabled={busy} className="primary" onClick={() => submit("approve")}>通过并模拟退款</button>
      </div>}
      {!pending && !order.remaining && <p>订单已全额退款。</p>}
      {!pending && !!order.remaining && !actions.apply && <p>暂无待审核申请。切换到「客服」可继续申请退款。</p>}
    </div>
    {actions.apply && <form onSubmit={e => { e.preventDefault(); if (!invalid) submit("apply"); }}>
      <h3>{latest ? "再次申请" : "申请退款"}</h3>
      <div className="fields">
        <label>退款金额（元）<input value={amount} onChange={e => setAmount(e.target.value)}
          placeholder="0.00" inputMode="decimal" aria-invalid={!!amount && invalid} /></label>
        <label>退款原因<select value={reason} onChange={e => setReason(e.target.value)}>
          {["退差价", "商品破损", "取消订单", "退还运费"].map(label => <option key={label}>{label}</option>)}
        </select></label>
      </div>
      {amount && invalid && <p role="alert">金额须大于零且不超过 {money(order.remaining)}，最多两位小数。</p>}
      <div className="row"><span>{invalid ? "提交后由财务审核" : "通过后可退余额 " + money(order.remaining - cents)}</span>
        <button className="primary" disabled={invalid || busy}>提交申请</button></div>
    </form>}
    {error && <p role="alert">{error}</p>}
    {order.records.length > 1 && <details>
      <summary>历史申请（{order.records.length - 1}）</summary>
      {order.records.slice(1).map(r => <p key={r.id}>{r.id} · {r.reason} · {money(r.cents)} · {states[r.status]}</p>)}
    </details>}
  </section>;
}

function App() {
  const [orders, setOrders] = useState([]);
  const [selected, select] = useState(null);
  const [role, setRole] = useState("support");
  const [error, setError] = useState(false);
  const current = orders.find(o => o.id === selected) || orders[0];

  function refresh(...updates) {
    setOrders(old => {
      if (!old.length) return updates;
      return old.map(o => updates.find(u => u.id === o.id && u.version >= o.version) || o);
    });
  }

  async function load() {
    try {
      const response = await fetch("/api/orders", { cache: "no-store" });
      if (!response.ok) throw new Error();
      refresh(...await response.json());
      setError(false);
    } catch {
      setError(true);
    }
  }
  useEffect(() => { void load(); }, []);

  return <>
    <header><div className="wrap row">
      <div className="brand"><b>AgentHub</b> <span>业务示例</span></div>
      <span className="badge">模拟环境</span>
    </div></header>
    <main className="wrap">
      <div className="row heading">
        <h1>订单退款</h1>
        <div className="roles"><span>当前角色</span>
          <div>{[["support", "客服"], ["review", "财务"]].map(([value, label]) =>
            <button key={value} aria-pressed={value === role} onClick={() => setRole(value)}>{label}</button>
          )}</div>
        </div>
      </div>
      {error && <p role="alert">订单读取失败，请重试。</p>}
      <div className="grid">
        <section className="orders">
          <div className="row"><h3>全部订单 · {orders.length}</h3><button onClick={load}>↻ 刷新</button></div>
          <select aria-label="选择订单" value={current?.id || ""} onChange={e => select(e.target.value)}>
            {orders.map(o => <option key={o.id} value={o.id}>{o.id}　{o.product} · {status(o)}</option>)}
          </select>
          {orders.map(o => <button key={o.id} aria-pressed={current.id === o.id} onClick={() => select(o.id)}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d={drawings[o.product]}/></svg>
            <div><b>{o.product}</b><small className="mono">{o.id}</small></div>
            <span className={o.records[0]?.status}>{status(o)}</span>
          </button>)}
        </section>
        {current && <Detail key={[current.id, current.version, role].join("-")} order={current} role={role} refresh={refresh}/>}
      </div>
      <footer>虚构订单 · 角色仅用于演示 · 不发生真实转账</footer>
    </main>
  </>;
}

createRoot(document.getElementById("root")).render(<App/>);
