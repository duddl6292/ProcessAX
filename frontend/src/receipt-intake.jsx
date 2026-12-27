import React, {useState} from 'react'
import {Check, FileText} from 'lucide-react'

const ROW_LABELS = {
  ready:'확정 가능', invalid:'오류', duplicate:'이미 반영됨', confirmed:'입고 반영 완료',
}

export function ReceiptIntake({onPreview,onConfirm}) {
  const [file,setFile] = useState(null)
  const [csv,setCsv] = useState('')
  const [result,setResult] = useState(null)
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)

  function choose(event) {
    setFile(event.target.files[0] ?? null)
    setCsv('')
    setResult(null)
    setError('')
  }
  async function preview(event) {
    event.preventDefault()
    setBusy(true)
    setResult(null)
    setError('')
    try {
      if (file.size > 10_000) throw new Error('10 KB 이하의 UTF-8 CSV를 선택해 주세요.')
      const text = await file.text()
      const checked = await onPreview(text)
      setCsv(text)
      setResult(checked)
    } catch (failure) {setError(failure.message)}
    finally {setBusy(false)}
  }
  async function confirm() {
    setBusy(true)
    setError('')
    try {setResult(await onConfirm(csv))}
    catch (failure) {setError(failure.message)}
    finally {setBusy(false)}
  }

  return <>
    <div className="page-intro"><div><h1>입고 검수</h1><p>구매 검토 요청의 입고 CSV를 확인하고 재고에 반영합니다.</p></div></div>
    <section className="panel table-panel" aria-busy={busy}>
      <div className="panel-heading"><h2><FileText size={17}/> 입고 CSV</h2></div>
      <form className="receipt-form" onSubmit={preview}>
        <label htmlFor="receipt-file">CSV 파일 선택</label>
        <input id="receipt-file" type="file" accept=".csv,text/csv" disabled={busy} onChange={choose}/>
        <p>구매 검토 요청 상세에서 입고 CSV 양식을 받을 수 있어요. UTF-8 CSV를 한 번에 50행까지 검수합니다.</p>
        <button className="primary" disabled={!file||busy} type="submit">CSV 미리보기</button>
      </form>
      {error && <p className="weekly-feedback" role="alert">{error}</p>}
    </section>
    {result && <section className="panel table-panel" aria-busy={busy}>
      <div className="panel-heading"><h2>검수 결과</h2>
        <button className="primary" disabled={busy||result.invalid_count>0||!result.ready_count} onClick={confirm}>
          <Check size={16}/> 입고 확정
        </button></div>
      <p className="table-note" role="status">확정 가능 {result.ready_count}행 · 오류 {result.invalid_count}행 · 이미 반영 {result.duplicate_count}행 · 확정 완료 {result.confirmed_count}행</p>
      <div className="table-scroll"><table className="receipt-table"><thead><tr>
        <th scope="col">CSV 행</th><th scope="col">입고 ID</th><th scope="col">구매 요청 ID</th>
        <th scope="col">장비 · 사업장</th><th scope="col">수량</th><th scope="col">상태</th>
      </tr></thead><tbody>{result.rows.map(row=><tr key={row.line}>
        <td>{row.line}</td><td>{row.receipt_id || '—'}</td><td>{row.request_id || '—'}</td>
        <td>{row.sku || '—'} · {row.site || '—'}</td><td>{row.quantity || '—'}</td>
        <td><strong>{ROW_LABELS[row.status]}</strong>{row.errors.length>0 && <small>{row.errors.join(' ')}</small>}</td>
      </tr>)}</tbody></table></div>
    </section>}
  </>
}
