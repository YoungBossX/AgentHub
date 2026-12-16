import { useEffect, useState, type FormEvent } from 'react'
type Entry = { id:string, name:string, email:string }

export default function App() {
  const [rows, setRows] = useState<Entry[]>([])
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [problem, setProblem] = useState('')
  const [saving, setSaving] = useState(false)

  async function refresh() {
    const response = await fetch('/api/contacts')
    if (!response.ok) throw Error('网络异常')
    setRows(await response.json())
  }
  useEffect(() => { void refresh().catch(() => setRows([])) }, [])

  async function submit(e:FormEvent) {
    e.preventDefault()
    setSaving(true)
    setProblem('')
    try {
      const response = await fetch('/api/contacts', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({name,email})
      })
      if (!response.ok) throw Error('提交失败')
      await response.json()
      await refresh()
      setName('')
      setEmail('')
    } catch {
      setProblem('保存失败，请重试')
    } finally {
      setSaving(false)
    }
  }

  return <main style={{maxWidth:'100%', padding:8}}>
    <h1 id="demo-heading">客户名录</h1>
    <form onSubmit={submit}>
      <label>姓名<input required value={name} onChange={e=>setName(e.target.value)} /></label>
      <label>邮箱<input required type="email" value={email} onChange={e=>setEmail(e.target.value)} /></label>
      <button type="submit" disabled={saving}>新增联系人</button>
    </form>
    {problem && <p role="alert">{problem}</p>}
    {!rows.length && <p>暂无联系人，请新增联系人。</p>}
    <ul aria-label="联系人列表">{rows.map(r=><li key={r.id}>{r.name}</li>)}</ul>
  </main>
}
