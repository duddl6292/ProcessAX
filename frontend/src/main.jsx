import React, { useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, ArrowDownRight, ArrowRight, ArrowUpRight, BookOpen, Boxes, Check,
  CalendarDays, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, ClipboardList, Clock3, Download, FileText, FlaskConical,
  LayoutDashboard, Menu, Plus, Search, ShieldCheck, Sparkles, SquareStack, Workflow, X,
} from 'lucide-react'
import './styles.css'
import {WeeklyReportPrint} from './weekly-report-print'
import {RequestReviewPrint} from './request-review-print'
import {ReceiptIntake} from './receipt-intake'

const LABELS = {
  draft: '초안', pending: '승인 대기', reserved: '예약 완료',
  purchase_review: '구매 검토 접수', rejected: '반려', stock_conflict: '재고 변경',
  allocate: '지급 요청', purchase: '구매 검토', clarify: '입력 확인',
  policy_only: '규정 안내', no_evidence: '근거 없음', limit: '한도 초과',
  draft_created: '초안 생성', submitted: '요청 제출', stock_received: '입고 반영',
}
const NAV = [
  ['overview', '워크벤치', LayoutDashboard],
  ['requests', '요청 및 승인', ClipboardList],
  ['receipts', '입고 검수', SquareStack],
  ['inventory', '재고 현황', Boxes],
  ['knowledge', '규정 문서', BookOpen],
  ['audit', '감사 이력', ShieldCheck],
  ['weekly', '주간보고', CalendarDays],
  ['evaluation', '검색 평가', FlaskConical],
]
const REVIEWER_PAGES = ['receipts','weekly']
const EXAMPLES = [
  ['신규 입사자', '서울 본사 입사자 두 명에게 모니터 한 대씩 지급해줘'],
  ['재고 부족', '대전 운영센터 노트북 1대 지급할 수 있어?'],
  ['정책 한도', '서울 본사 모니터 5대를 신청하고 싶어'],
]
const TRACE_NAMES = {
  interpret:'요청 분석', retrieve_policy:'규정 검색', read_inventory:'재고 조회',
  apply_rules:'정책 판단', gemini_policy_summary:'Gemini 규정 요약', summary_fallback:'원문 근거 표시',
}
const dateTime = new Intl.DateTimeFormat('ko-KR', { month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', timeZone:'Asia/Seoul' })
const displayDate = value => value ? dateTime.format(new Date(value)) : '—'
const shortId = value => value?.slice(0,8).toUpperCase()
const urlPage = () => NAV.some(([id]) => id === location.hash.slice(1)) ? location.hash.slice(1) : 'overview'

async function api(path, payload) {
  const response = await fetch('/api' + path, payload === undefined ? {} : {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload),
  })
  const body = await response.json()
  if (!response.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : '입력값을 확인한 뒤 다시 시도해 주세요.'
    const failure = new Error(detail)
    failure.status = response.status
    throw failure
  }
  return body
}

function Status({value}) {
  return <span className={'status status-' + value}><span />{LABELS[value] || value}</span>
}

function Empty({icon: Icon=FileText, title, children}) {
  return <div className="empty"><div className="empty-icon"><Icon size={23}/></div><strong>{title}</strong>{children && <p>{children}</p>}</div>
}

function PanelTitle({icon: Icon, title, action}) {
  return <div className="panel-heading"><h2>{Icon && <Icon size={17}/>} {title}</h2>{action}</div>
}

function printWithFilename(filename) {
  const title = document.title
  document.title = filename
  window.addEventListener('afterprint',()=>{document.title=title},{once:true})
  window.print()
}

function downloadText(content, type, filename) {
  const url = URL.createObjectURL(new Blob([content],{type}))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}

function Overview({actor, choices, requests, inventory, policies, onAnalyze, onSubmit, onDetail, busy, open, flash}) {
  const [question,setQuestion] = useState('')
  const [intent,setIntent] = useState({site:'',sku:'',quantity:''})
  const [manual,setManual] = useState(false)
  const [draft,setDraft] = useState(null)
  const [clientRequest,setClientRequest] = useState(null)
  const questionBox = useRef(null)
  const reviewRole = actor.role === 'reviewer'
  const currentPolicies = policies.filter(item=>item.current).length
  const pending = requests.filter(row=>row.status==='pending').length
  const available = inventory.reduce((sum,row)=>sum+row.available,0)
  const metric = [
    ['가용 장비',available,'개','사업장 2곳',Boxes],
    ['승인 대기',pending,'건',reviewRole ? '운영 검토 대상' : '내가 제출한 요청',Clock3],
    ['현행 규정',currentPolicies,'개','접근 가능한 문서',BookOpen],
  ]
  function setField(name,value) {
    setIntent(current=>({...current,[name]:value}))
    setDraft(null)
  }
  async function analyze(event) {
    event.preventDefault()
    const fingerprint = JSON.stringify([question,intent])
    const key = clientRequest?.fingerprint === fingerprint ? clientRequest.key : crypto.randomUUID()
    setClientRequest({fingerprint,key})
    const result = await onAnalyze({key,question,site:intent.site||null,sku:intent.sku||null,quantity:intent.quantity ? Number(intent.quantity) : null})
    if (result) {
      setDraft(result)
      if (result.analysis.route==='clarify') setManual(true)
    }
  }
  async function submit() {
    const result = await onSubmit(draft.id)
    if (result) {
      setDraft(result)
      setClientRequest(null)
    }
  }
  return <>
    <div className="page-intro"><div><h1>운영 요청 워크벤치</h1><p>규정과 가용 재고를 확인하고, 장비 요청을 접수하세요.</p></div><span className="solid-badge"><span /> 가상 회사 데이터</span></div>
    <div className="metrics">{metric.map(([label,n,unit,sub,Icon])=><div className="metric" key={label}>
      <div className="metric-top"><span>{label}</span><span className="metric-icon"><Icon size={17}/></span></div>
      <div className="metric-value">{n}<span>{unit}</span></div><p>{sub}</p>
    </div>)}</div>
    <div className="board-grid">
      <section className="panel compose">
        <PanelTitle icon={Workflow} title={reviewRole ? '승인자 워크벤치' : '새 장비 요청'}/>
        {reviewRole ? <div className="review-intro"><Empty icon={ClipboardList} title="제출된 요청을 검토하세요">신청자가 확인한 규정, 조회한 재고와 처리 이력을 한 화면에서 볼 수 있습니다.</Empty>
          <button className="primary" onClick={()=>open('requests')}>승인 대기 목록 열기 <ArrowRight size={16}/></button></div> :
        <form className="compose-body" onSubmit={analyze}>
          <label className="field-title" htmlFor="request-question">어떤 장비가 필요하세요?</label>
          <textarea ref={questionBox} id="request-question" value={question} maxLength={400}
            onChange={event=>{setQuestion(event.target.value);setDraft(null)}} placeholder="사업장, 장비명, 필요한 수량을 입력하세요."/>
          <div className="editor-footer"><span>{question.length}/400</span><button type="button" className="text-btn" onClick={()=>setManual(!manual)} aria-expanded={manual}>항목 직접 입력 <ChevronDown size={14}/></button></div>
          {manual && <div className="manual-grid">
            <label>사업장<select value={intent.site} onChange={event=>setField('site',event.target.value)}><option value="">선택</option>{Object.entries(choices.sites).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
            <label>장비<select value={intent.sku} onChange={event=>setField('sku',event.target.value)}><option value="">선택</option>{Object.entries(choices.items).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
            <label>수량<input type="number" min="1" max="100" value={intent.quantity} onChange={event=>setField('quantity',event.target.value)}/></label>
          </div>}
          <div className="examples" aria-label="예시 요청">{EXAMPLES.map(([label,example])=><button key={label} type="button" className="chip" onClick={()=>{setQuestion(example);setIntent({site:'',sku:'',quantity:''});setDraft(null);questionBox.current?.focus()}}>{label}<ArrowUpRight size={12}/></button>)}</div>
          <button className="primary" disabled={busy || (!question.trim() && !Object.values(intent).every(Boolean))} type="submit">{busy ? '처리 중…' : '규정과 재고 확인'}<ArrowRight size={17}/></button>
          {flash?.kind==='error' && <p className="inline-error" role="alert">{flash.text}</p>}
        </form>}
      </section>
      <section className="panel evidence">
        <PanelTitle icon={BookOpen} title="검토 결과" action={draft && <Status value={draft.status==='draft'?draft.analysis.route:draft.status}/>}/>
        {draft ? <DraftView draft={draft} onSubmit={submit} onDetail={onDetail} busy={busy}/> :
          <Empty icon={Search} title={reviewRole?'승인 상세 보기':'요청을 입력해 주세요'}>{reviewRole?'목록에서 요청을 열면 관련 근거와 처리 내역을 확인할 수 있습니다.':'확인 결과에 지급 규정, 가용 수량, 승인 절차가 표시됩니다.'}</Empty>}
      </section>
    </div>
    <section className="panel table-panel"><PanelTitle icon={Clock3} title="최근 요청" action={<button className="text-btn" onClick={()=>open('requests')}>전체 보기 <ArrowRight size={15}/></button>}/>
      <RequestTable rows={requests.slice(0,5)} onDetail={onDetail}/></section>
  </>
}

function SourceRows({sources, showExcerpts=true}) {
  if (!sources.length) return <p className="soft-text">표시할 원문이 없습니다.</p>
  return <div className="source-list">{sources.map(source=><details key={source.ref} className="source-row">
    <summary><FileText size={15}/><span><strong>{source.document}</strong><small>{source.heading} · v{source.version}</small></span><ChevronDown size={15}/></summary>
    {showExcerpts && <p>{source.excerpt}</p>}
  </details>)}</div>
}

function DraftView({draft, onSubmit, onDetail, busy}) {
  const analysis = draft.analysis
  return <div className="evidence-body">
    <p className="decision">{analysis.message}</p>
    {analysis.inventory && <div className="inventory-strip"><Boxes size={17}/><span>{analysis.inventory.site_name} · {analysis.inventory.item_name}</span><strong>{analysis.inventory.available}개 가용</strong></div>}
    <SourceRows sources={analysis.evidence}/>
    {analysis.summary && <div className="ai-note"><strong>Gemini 규정 요약</strong><p>{analysis.summary.summary}</p></div>}
    {draft.status==='draft' && ['allocate','purchase'].includes(analysis.route) &&
      <button className="primary" disabled={busy} onClick={onSubmit}>운영 승인자에게 제출 <ArrowRight size={16}/></button>}
    {draft.status!=='draft' && <button className="secondary" onClick={()=>onDetail(draft.id)}>요청 상세 열기 <ArrowRight size={15}/></button>}
  </div>
}

function RequestTable({rows,onDetail}) {
  if (!rows.length) return <Empty icon={ClipboardList} title="표시할 요청이 없습니다">장비 요청을 제출하면 여기에 표시됩니다.</Empty>
  return <div className="table-scroll"><table><thead><tr><th scope="col">요청</th><th scope="col">사업장</th><th scope="col">상태</th><th scope="col">갱신 시각</th><th scope="col"><span className="sr-only">상세</span></th></tr></thead>
    <tbody>{rows.map(row=><tr key={row.id}>
      <td><button className="link-title" onClick={()=>onDetail(row.id)}>{row.question}</button><small>#{shortId(row.id)}</small></td>
      <td>{row.analysis.inventory?.site_name || '—'}</td><td><Status value={row.status}/></td>
      <td>{displayDate(row.updated_at)}</td><td><button className="icon-btn" aria-label="요청 상세 열기" onClick={()=>onDetail(row.id)}><ChevronRight size={17}/></button></td>
    </tr>)}</tbody></table></div>
}

function DecisionTimeline({detail,choices}) {
  const {analysis} = detail
  const {intent,inventory} = analysis
  const finalEvent = detail.audit?.find(event=>event.event===detail.status)
  const inventoryCheck = finalEvent?.metadata?.inventory_check
  const availableBefore = inventoryCheck?.available_before
  const missingStockLabel = inventoryCheck ? '재고 항목 없음' : '당시 기록 없음'
  const policyRefs = analysis.policy_refs ?? []
  const applied = analysis.evidence.filter(source=>policyRefs.includes(source.ref))
  const related = analysis.evidence.filter(source=>!policyRefs.includes(source.ref))
  const expectsInventoryCheck = ['reserved','stock_conflict'].includes(detail.status)
  return <div>
    <h3>요청 판단 과정</h3>
    <ol className="decision-timeline">
      <li>
        <h4>요청 해석</h4>
        <dl className="decision-values">
          <div><dt>사업장</dt><dd>{choices.sites[intent.site] ?? '확인 필요'}</dd></div>
          <div><dt>장비</dt><dd>{choices.items[intent.sku] ?? '확인 필요'}</dd></div>
          <div><dt>요청 수량</dt><dd>{intent.quantity == null ? '확인 필요' : `${intent.quantity}개`}</dd></div>
        </dl>
      </li>
      <li>
        <h4>{applied.length ? '적용 규정' : '분석에서 확인한 규정'}</h4>
        <SourceRows sources={applied.length ? applied : related}/>
        {applied.length > 0 && related.length > 0 && <details className="decision-extra">
          <summary>함께 검색한 규정 {related.length}건</summary><SourceRows sources={related}/>
        </details>}
      </li>
      <li>
        <h4>가용 재고 확인</h4>
        <dl className="decision-values">
          <div><dt>요청 분석 시</dt><dd>{inventory ? `${inventory.available}개` : '조회 기록 없음'}</dd>
            {inventory && analysis.inventory_checked_at && <small>{displayDate(analysis.inventory_checked_at)}</small>}</div>
          {(inventoryCheck || expectsInventoryCheck) && <div className={detail.status==='stock_conflict'?'decision-stock-alert':undefined}>
            <dt>승인 직전</dt>
            <dd>{availableBefore == null ? missingStockLabel : `${availableBefore}개`}</dd>
          </div>}
          {inventoryCheck?.available_after != null && <div><dt>승인 처리 직후</dt><dd>{inventoryCheck.available_after}개</dd></div>}
        </dl>
        {detail.status==='stock_conflict' && <p className="decision-stock-explanation">
          {availableBefore != null
            ? `승인 직전 가용 ${availableBefore}개가 요청 ${intent.quantity}개보다 적어 예약을 보류했습니다.`
            : '승인 시 가용 재고 조건을 충족하지 못해 예약을 보류했습니다.'}
        </p>}
      </li>
      <li>
        <h4>처리 경로 제안</h4>
        <p className="decision-result"><Status value={analysis.route}/><span>{analysis.message}</span></p>
      </li>
      <li>
        <h4>담당자 결정</h4>
        <p className="decision-result"><strong>{LABELS[detail.status]}</strong>
          {detail.reviewer_name && <span>{detail.reviewer_name} · {displayDate(finalEvent?.created_at ?? detail.updated_at)}</span>}
          {finalEvent?.metadata?.reserved_qty > 0 && <span>{finalEvent.metadata.reserved_qty}개 예약</span>}
        </p>
        {detail.review_note && <p className="info-note"><strong>검토 메모</strong> {detail.review_note}</p>}
      </li>
    </ol>
  </div>
}

function Requests({actor,choices,rows,detail,onDetail,review,busy,open}) {
  const [filter,setFilter] = useState('all')
  const [note,setNote] = useState('')
  const detailPanel = useRef(null)
  const reviewed = Boolean(detail?.reviewed_by)
  useEffect(()=>{
    setNote('')
    detailPanel.current?.scrollIntoView({block:'start'})
  },[detail?.id])
  function downloadReceiptTemplate() {
    const {site,sku,quantity} = detail.analysis.intent
    const csv = ['receipt_id,request_id,site,sku,quantity', ['IN-'+detail.id,detail.id,site,sku,quantity].join(','),''].join('\r\n')
    downloadText('\uFEFF'+csv,'text/csv;charset=utf-8','입고_'+shortId(detail.id)+'.csv')
  }
  return <>
    <div className="page-intro"><div><h1>요청 및 승인</h1><p>검토 근거와 처리 내역을 확인하세요.</p></div><button className="secondary" onClick={()=>open('overview')}><Plus size={17}/> 워크벤치 열기</button></div>
    <section className="panel table-panel">
      <PanelTitle icon={ClipboardList} title={actor.role==='reviewer'?'운영 요청 목록':'내 요청 목록'} action={<select aria-label="요청 상태 필터" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">전체 상태</option><option value="pending">승인 대기</option><option value="reserved">예약 완료</option><option value="purchase_review">구매 검토</option><option value="stock_conflict">재고 변경</option></select>}/>
      <RequestTable rows={filter==='all' ? rows : rows.filter(row=>row.status===filter)} onDetail={onDetail}/>
    </section>
    {detail && <section className="panel detail-panel" ref={detailPanel}>
      <PanelTitle icon={FileText} title={'요청 #' + shortId(detail.id)} action={<div className="buttons detail-actions">
        <Status value={detail.status}/>
        {reviewed && <button className="secondary" onClick={()=>printWithFilename('장비_요청_검토서_'+shortId(detail.id))}>
          <FileText size={15}/> 검토서 PDF로 저장
        </button>}
      </div>}/>
      <p className="detail-question">{detail.question}</p>
      <div className="detail-inner"><DecisionTimeline detail={detail} choices={choices}/><div>
        {detail.current_inventory && <div className="inventory-strip"><Boxes size={17}/><span>{detail.current_inventory.site_name} · 현재 가용 재고</span><strong>{detail.current_inventory.available}개</strong></div>}
        {actor.role==='reviewer' && detail.status==='pending' && <div className="decision-form">
          <label htmlFor="decision-note">검토 메모</label><textarea id="decision-note" value={note} maxLength={240} onChange={e=>setNote(e.target.value)} placeholder="선택 입력"/>
          <div className="buttons"><button className="primary" disabled={busy} onClick={()=>review(detail.id,true,note)}><Check size={16}/> 요청 승인</button><button className="secondary" disabled={busy} onClick={()=>review(detail.id,false,note)}><X size={16}/> 반려</button></div>
        </div>}
        {actor.role==='reviewer' && detail.status==='purchase_review' && <div className="receipt-template">
          <button className="secondary" onClick={downloadReceiptTemplate}><Download size={15}/> 입고 CSV 양식</button>
          <button className="text-btn" onClick={()=>open('receipts')}>입고 검수 열기 <ArrowRight size={15}/></button>
        </div>}
        <h3>처리 이력</h3><ol className="steps">{(detail.audit||[]).map(event=><li key={event.id}>
          <span>{LABELS[event.event] || event.event}{event.metadata.received_qty && ' · '+event.metadata.received_qty+'개'}
            {event.metadata.receipt_id && <small className="receipt-event-id">{event.metadata.receipt_id}</small>}
          </span>
          <small>{displayDate(event.created_at)}</small>
        </li>)}</ol>
        <details className="decision-extra"><summary>기술 실행 단계</summary><ol className="steps">
          {detail.analysis.trace.map(step=><li key={step.step}><span>{TRACE_NAMES[step.step] || step.step}</span><small>{step.duration_ms.toFixed(2)} ms</small></li>)}
        </ol></details>
      </div></div>
      {reviewed && <RequestReviewPrint detail={detail} choices={choices} labels={LABELS}
        formatTime={time=>reportTime.format(new Date(time))}/>}
    </section>}
  </>
}

function Inventory({rows}) {
  const [site,setSite] = useState('')
  return <><div className="page-intro"><div><h1>재고 현황</h1><p>사업장별 보유·예약·가용 수량을 조회합니다.</p></div><span className="solid-badge"><span /> 가상 재고 DB</span></div>
    <section className="panel table-panel"><PanelTitle icon={Boxes} title="장비 목록" action={<select aria-label="사업장 필터" value={site} onChange={e=>setSite(e.target.value)}><option value="">전체 사업장</option><option value="seoul">서울 본사</option><option value="daejeon">대전 운영센터</option></select>}/>
      <div className="table-scroll"><table><thead><tr><th>장비</th><th>사업장</th><th>보유</th><th>예약</th><th>가용</th></tr></thead>
      <tbody>{rows.filter(row=>!site||site===row.site).map(row=><tr key={row.site+row.sku}><td><strong>{row.item_name}</strong><small>{row.sku}</small></td><td>{row.site_name}</td><td>{row.on_hand}개</td><td>{row.reserved}개</td><td><strong className={row.available?'':'warn-text'}>{row.available}개</strong></td></tr>)}</tbody></table></div>
    </section></>
}

function Knowledge({docs,actor,onPublish}) {
  const [q,setQ] = useState('')
  const [search,setSearch] = useState(null)
  const [error,setError] = useState(null)
  const [waiting,setWaiting] = useState(false)
  const [publishing,setPublishing] = useState(false)
  const [publication,setPublication] = useState({code:'',title:'',version:'1.0',visibility:'staff',markdown:''})
  const update = (key,value)=>setPublication(current=>({...current,[key]:value}))
  async function publish(event) {
    event.preventDefault()
    const result = await onPublish(publication)
    if (result) {
      setPublishing(false)
      setSearch(null)
      setPublication({code:'',title:'',version:'1.0',visibility:'staff',markdown:''})
    }
  }
  async function lookup(event) {
    event.preventDefault()
    setWaiting(true)
    setError(null)
    try {setSearch((await api('/knowledge?q='+encodeURIComponent(q))).results)}
    catch (err) {setError(err.message)}
    finally {setWaiting(false)}
  }
  return <><div className="page-intro"><div><h1>규정 문서</h1><p>변경 버전과 검색에 사용된 원문을 확인하세요.</p></div>{actor.role==='reviewer'&&<button className="secondary" onClick={()=>setPublishing(!publishing)}><Plus size={16}/> 보충 문서 등록</button>}</div>
    {publishing && <section className="panel knowledge-search">
      <PanelTitle icon={FileText} title="가상 보충 문서 등록" />
      <form className="publication-form" onSubmit={publish}>
        <div className="publication-fields">
          <label>문서 코드<input required pattern="[A-Z][A-Z0-9\-]{1,23}" placeholder="TEAM-GUIDE" value={publication.code} onChange={e=>update('code',e.target.value.toUpperCase())}/></label>
          <label>문서 제목<input required maxLength={70} value={publication.title} onChange={e=>update('title',e.target.value)}/></label>
          <label>버전<input required maxLength={14} value={publication.version} onChange={e=>update('version',e.target.value)}/></label>
          <label>열람 범위<select value={publication.visibility} onChange={e=>update('visibility',e.target.value)}><option value="staff">전체 데모 역할</option><option value="reviewer">운영 승인자</option></select></label>
        </div>
        <label>Markdown 본문<textarea required minLength={20} maxLength={5000} value={publication.markdown} onChange={e=>update('markdown',e.target.value)} placeholder={'## 이용 절차\n가상 문서 본문을 입력하세요.'}/></label>
        <p className="table-note">같은 문서 코드에 새 버전을 등록하면 이전 버전은 검색 대상에서 빠집니다.</p>
        <button className="primary" type="submit">검색용으로 등록</button>
      </form>
    </section>}
    <section className="panel knowledge-search">
      <PanelTitle icon={Search} title="현행 규정 검색" />
      <form onSubmit={lookup} className="search-row"><input value={q} onChange={e=>setQ(e.target.value)} maxLength="300" placeholder="예: 장비 지급 한도는 몇 대야?" aria-label="규정 검색어"/><button className="primary" disabled={!q.trim()||waiting} type="submit">{waiting?'검색 중…':'검색'}</button></form>
      {error&&<p className="inline-error">{error}</p>}
      {search!==null && <div className="search-results"><SourceRows sources={search}/></div>}
    </section>
    <div className="document-grid">{docs.map(doc=><section className="panel document-card" key={doc.id}><div className="doc-top"><span className="metric-icon"><FileText size={19}/></span><span className={doc.current?'plain-badge':'archive-badge'}>{doc.current?'현행':'이전 버전'}</span></div><h2>{doc.title}</h2><p>{doc.abstract}</p><small>v{doc.version} · 시행 {doc.effective}{doc.visibility==='reviewer'&&' · 승인자 전용'}</small><SourceRows sources={doc.sections}/></section>)}</div>
  </>
}

function Audit({events,onDetail}) {
  return <><div className="page-intro"><div><h1>감사 이력</h1><p>누가, 언제, 어떤 상태로 요청을 처리했는지 확인합니다.</p></div></div>
    <section className="panel table-panel"><PanelTitle icon={ShieldCheck} title="최근 작업 기록"/>
      {events.length ? <div className="table-scroll"><table><thead><tr><th>시각</th><th>요청</th><th>처리자</th><th>이벤트</th><th>수량</th></tr></thead>
      <tbody>{events.map(event=>{
        const quantity = event.metadata.received_qty ?? event.metadata.reserved_qty
        return <tr key={event.id}><td>{displayDate(event.created_at)}</td><td><button className="link-title" onClick={()=>onDetail(event.request_id)}>#{shortId(event.request_id)}</button></td><td>{event.actor==='reviewer-demo'?'이도현':'한서윤'}</td><td><Status value={event.event}/></td><td>{quantity==null?'—':quantity+'개'}</td></tr>
      })}</tbody></table></div>:<Empty icon={ShieldCheck} title="기록이 없습니다"/>}
    </section></>
}

const REPORT_GROUPS = [
  ['received', '접수', '이 주에 제출한 요청', ClipboardList],
  ['processed', '검토 처리', '이 주에 검토 결과가 기록된 요청', Check],
  ['pending', '승인 대기', '집계 기준 시점까지 결과가 없는 요청', Clock3],
]
const REPORT_OUTCOMES = ['reserved', 'purchase_review', 'rejected', 'stock_conflict']
const DRAFT_PROVIDERS = {gemini:'Gemini', rules:'규칙 기반', rules_fallback:'규칙 기반 대체'}
const NOTIFICATION_LABELS = {ready:'미전송', queued:'전송 대기', sending:'전송 중', sent:'전달 완료', failed:'전달 실패'}
const NOTIFICATION_FAILURES = {timeout:'수신 응답 시간 초과', connection_error:'수신 서버에 연결할 수 없음', invalid_url:'수신 주소 확인 필요'}
const reportTime = new Intl.DateTimeFormat('ko-KR', {
  year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', timeZone:'Asia/Seoul',
})

function adjacentWeek(week, days) {
  const start = new Date(`${week}T00:00:00Z`)
  start.setUTCDate(start.getUTCDate() + days)
  return start.toISOString().slice(0,10)
}

function reportOpening(report) {
  return `장비 요청 ${report.counts.received}건을 접수했고, ${report.counts.processed}건을 검토 처리했습니다.`
}

function reportSummary(report) {
  const outcomes = REPORT_OUTCOMES.map(key=>`${LABELS[key]} ${report.outcomes[key]}건`).join(' · ')
  return `${reportOpening(report)} 처리 내역은 ${outcomes}이며, 승인 대기는 ${report.counts.pending}건입니다.`
}

function reportEvent(event) {
  return `${LABELS[event.event]} · ${reportTime.format(new Date(event.created_at))} · 감사 이벤트 ${event.id}`
}

function weeklyReportFilename(report) {
  return `장비_운영_주간보고_${report.week_start}${report.review?.finalized_at ? '_확정본' : ''}`
}

function downloadWeeklyReport(report) {
  const review = report.review
  const finalized = Boolean(review?.finalized_at)
  const lines = [
    `# 장비 운영 주간보고 ${finalized ? '확정본' : '초안'}`, '',
    `기간 ${report.week_start} ~ ${report.week_end} (한국시간)`, '', reportSummary(report), '',
  ]
  if (review) lines.push(`집계 스냅샷 생성 ${reportTime.format(new Date(review.created_at))}`, '')
  if (finalized) lines.push(`확정 ${review.finalized_name} · ${reportTime.format(new Date(review.finalized_at))}`, '')
  if (report.draft?.actions.length) {
    lines.push(`## 후속 조치 (${DRAFT_PROVIDERS[report.draft.provider]}${finalized ? ' · 담당자 확정' : ' · 초안'})`, '')
    for (const action of report.draft.actions) {
      lines.push(`- **${action.label} ${action.count}건** · ${action.text.replace(/\r?\n/g,'\n  ')}`)
      for (const source of action.sources) {
        lines.push(`  - 규정 ${source.document} · ${source.heading} · ${source.ref}`)
        lines.push(`    > ${source.excerpt}`)
      }
      for (const event of action.events) lines.push(`  - 근거 요청 ${event.request_id} · ${reportEvent(event)}`)
    }
    lines.push('')
  }
  lines.push('## 담당자 검토', '', review?.note || '- 특이사항 및 다음 조치', '', '## 감사 이력 근거', '')
  for (const [key, label] of REPORT_GROUPS) {
    lines.push(`### ${label} (${report.counts[key]}건)`, '')
    for (const event of report.evidence[key]) {
      lines.push(`- 요청 ${event.request_id} · ${reportEvent(event)}`)
    }
    lines.push('')
  }
  downloadText(lines.join('\n'),'text/markdown;charset=utf-8',weeklyReportFilename(report)+'.md')
}

function WeeklyFollowUps({draft,onDetail,editable,edits,onEdit,busy}) {
  if (draft.provider === 'empty') return <p className="weekly-summary" role="status">근거로 삼을 검토 결과나 승인 대기 요청이 없습니다.</p>
  return <div className="weekly-follow-ups">
    <div className="weekly-draft-meta" role="status"><span className="plain-badge">{DRAFT_PROVIDERS[draft.provider]}</span>
      <span>{draft.provider==='rules_fallback' ? 'Gemini 초안을 사용할 수 없어 규정에 따른 초안을 표시했습니다.' : '규정과 감사 이력을 대조해 확인할 수 있습니다.'}</span></div>
    {draft.actions.map(action=><article className="weekly-action" key={action.topic}>
      <h3>{action.label} {action.count}건</h3>
      {editable ? <label className="weekly-edit">후속 조치 문장
        <textarea aria-label={`${action.label} 후속 조치`} value={edits[action.topic] ?? action.text}
          maxLength={800} disabled={busy} onChange={event=>onEdit(action.topic,event.target.value)}/>
      </label> : <p className="weekly-action-text">{action.text}</p>}
      <SourceRows sources={action.sources}/>
      <details className="weekly-event-list">
        <summary>근거 요청 {action.events.length}건 보기</summary>
        <ul>{action.events.map(event=><li key={event.id}>
          <button className="link-title" onClick={()=>onDetail(event.request_id)}>#{shortId(event.request_id)}</button> · {reportEvent(event)}
        </li>)}</ul>
      </details>
    </article>)}
  </div>
}

function WeeklyNotification({delivery,onSend,busy}) {
  const failure = delivery.http_status ? `HTTP ${delivery.http_status}` : NOTIFICATION_FAILURES[delivery.failure]
  return <div className="weekly-notification">
    <div>
      <h3>n8n 확정 알림</h3>
      <p role="status">{delivery.configured || delivery.attempts ? NOTIFICATION_LABELS[delivery.status] : '수신 주소 설정 필요'}
        {delivery.status==='failed' && failure && ` · ${failure}`}
        {delivery.status==='sent' && ` · ${reportTime.format(new Date(delivery.updated_at))}`}</p>
    </div>
    {delivery.configured && delivery.status!=='sent' && <button className="secondary" disabled={busy} onClick={onSend}>
      {delivery.attempts ? '알림 다시 보내기' : '알림 보내기'}
    </button>}
  </div>
}

function WeeklyReport({week,onWeek,onDetail,reviewEdit,onReviewEdit}) {
  const [report,setReport] = useState(null)
  const [error,setError] = useState('')
  const [reload,setReload] = useState(0)
  const [group,setGroup] = useState('received')
  const [operation,setOperation] = useState('')
  const [draftError,setDraftError] = useState('')

  useEffect(()=>{
    let active = true
    setError('')
    api('/reports/weekly/review' + (week ? `?week=${week}` : '')).then(data=>{
      if (active) setReport(data)
    }).catch(failure=>{
      if (active) setError(failure.message)
    })
    return ()=>{active=false}
  },[week,reload])

  const visible = report && report.week_start === (week || report.current_week_start) ? report : null
  const draft = visible?.draft
  const review = visible?.review
  const finalized = Boolean(review?.finalized_at)
  const editable = Boolean(review && !finalized)
  const busy = Boolean(operation)
  const input = editable && reviewEdit?.id === review.draft_id ? reviewEdit : {edits:{},note:review?.note || ''}
  const isCurrent = report?.week_start === report?.current_week_start
  function navigate(next) {
    setError('')
    setDraftError('')
    onWeek(next)
  }
  async function updateReport(action,path,payload) {
    setOperation(action)
    setDraftError('')
    try {
      setReport(await api(path,payload))
      onReviewEdit(null)
    } catch (failure) {
      setDraftError(failure.message)
    } finally {
      setOperation('')
    }
  }
  function editReview(changes) {
    onReviewEdit({...input,...changes,id:review.draft_id})
  }
  function downloadReport() {
    if (!editable) return downloadWeeklyReport(visible)
    const actions = draft.actions.map(action=>({...action,text:input.edits[action.topic] ?? action.text}))
    downloadWeeklyReport({...visible,draft:{...draft,actions},review:{...review,note:input.note}})
  }
  return <>
    <div className="page-intro"><div><h1>주간보고</h1><p>한 주의 업무 내역과 근거를 검토하고 보고서를 확정합니다.</p></div></div>
    <section className="panel table-panel">
      <PanelTitle icon={CalendarDays} title={visible ? `${visible.week_start} ~ ${visible.week_end}` : '보고 기간'}
        action={<div className="buttons weekly-controls">
          <button className="secondary" aria-label="이전 주" disabled={!visible || busy} onClick={()=>navigate(adjacentWeek(visible.week_start,-7))}><ChevronLeft size={15}/>이전 주</button>
          <button className="secondary" aria-label="다음 주" disabled={!visible || isCurrent || busy} onClick={()=>navigate(adjacentWeek(visible.week_start,7))}>다음 주<ChevronRight size={15}/></button>
        </div>}/>
      <p className="table-note">한국시간 월요일부터 일요일까지 집계합니다. {visible && (review ? `초안 생성 ${reportTime.format(new Date(review.created_at))}` : isCurrent ? '이번 주 승인 대기는 현재 기준입니다.' : '승인 대기는 일요일이 끝나는 시점 기준입니다.')}</p>
      {error && <div className="weekly-feedback" role="alert">{error} <button className="secondary" onClick={()=>{setError('');setReload(value=>value+1)}}>다시 조회</button>{week && <button className="secondary" onClick={()=>navigate('')}>이번 주</button>}</div>}
      {!visible && !error && <p className="table-note" role="status">보고서를 불러오는 중입니다.</p>}
    </section>
    {visible && <>
      <div className="metrics">{REPORT_GROUPS.map(([key,label,description,Icon])=><div className="metric" key={key}>
        <div className="metric-top">{label}<span className="metric-icon"><Icon size={17}/></span></div>
        <div className="metric-value">{visible.counts[key]}<span>건</span></div><p>{description}</p>
      </div>)}</div>
      <section className="panel table-panel" aria-busy={busy}>
        <PanelTitle icon={FileText} title={finalized ? '주간보고 확정본' : '보고 초안'} action={<div className="buttons weekly-controls">
          {!finalized && <button className={editable?'secondary':'primary'} disabled={busy}
            onClick={()=>updateReport('draft',`/reports/weekly/review?week=${visible.week_start}`,{})}><Sparkles size={15}/>
            {operation==='draft' ? '작성 중…' : editable ? '초안 다시 만들기' : '후속 조치 초안 만들기'}</button>}
          {finalized && <button className="primary" onClick={()=>printWithFilename(weeklyReportFilename(visible))}><FileText size={15}/>PDF로 저장</button>}
          <button className="secondary" onClick={downloadReport} disabled={busy}><Download size={15}/>Markdown 내려받기</button>
        </div>}/>
        <p className="weekly-summary">{reportOpening(visible)}</p>
        <dl className="weekly-outcomes" aria-label="검토 처리 내역">
          {REPORT_OUTCOMES.map(key=><div key={key}><dt>{LABELS[key]}</dt><dd>{visible.outcomes[key]}건</dd></div>)}
        </dl>
        {finalized && <p className="weekly-summary" role="status">확정 {review.finalized_name} · {reportTime.format(new Date(review.finalized_at))}</p>}
        {finalized && visible.notification && <WeeklyNotification delivery={visible.notification} busy={busy}
          onSend={()=>updateReport('notify',`/reports/weekly/notification?week=${visible.week_start}`,{})}/>}
        {draftError && <p className="weekly-feedback" role="alert">{draftError}</p>}
        {draft && <WeeklyFollowUps draft={draft} onDetail={onDetail} editable={editable} edits={input.edits}
          onEdit={(topic,text)=>editReview({edits:{...input.edits,[topic]:text}})} busy={busy}/>}
        {editable && <div className="weekly-review-form"><label className="weekly-edit">검토 메모
          <textarea aria-label="주간보고 검토 메모" placeholder="공유할 특이사항을 적으세요" value={input.note}
            maxLength={800} disabled={busy} onChange={event=>editReview({note:event.target.value})}/>
        </label><button className="primary" disabled={busy||Object.values(input.edits).some(text=>!text.trim())}
          onClick={()=>updateReport('finalize','/reports/weekly/finalize',{
            week:visible.week_start,draft_id:review.draft_id,edits:input.edits,note:input.note,
          })}><Check size={16}/>{operation==='finalize'?'확정 중…':'주간보고 확정'}</button></div>}
        {finalized && review.note && <div className="weekly-review-form"><h3>검토 메모</h3><p className="weekly-action-text">{review.note}</p></div>}
      </section>
      <section className="panel table-panel">
        <PanelTitle icon={ShieldCheck} title="집계 근거" action={<select value={group} onChange={event=>setGroup(event.target.value)} aria-label="집계 항목">
          {REPORT_GROUPS.map(([key,label])=><option key={key} value={key}>{label} ({visible.counts[key]}건)</option>)}
        </select>}/>
        {visible.evidence[group].length ? <div className="table-scroll"><table><thead><tr><th>시각 (한국시간)</th><th>요청</th><th>감사 이벤트</th></tr></thead>
          <tbody>{visible.evidence[group].map(event=><tr key={event.id}><td>{reportTime.format(new Date(event.created_at))}</td><td><button className="link-title" onClick={()=>onDetail(event.request_id)}>#{shortId(event.request_id)}</button></td><td><Status value={event.event}/></td></tr>)}</tbody></table></div>
          : <Empty icon={ShieldCheck} title="해당 항목의 이력이 없습니다"/>}
      </section>
      {finalized && <WeeklyReportPrint report={visible} groups={REPORT_GROUPS}
        outcomes={REPORT_OUTCOMES.map(key=>[key,LABELS[key]])} provider={DRAFT_PROVIDERS[draft?.provider]}
        formatTime={value=>reportTime.format(new Date(value))} formatEvent={reportEvent}/>}
    </>}
  </>
}

function WorkflowChecks() {
  const [result,setResult] = useState(null)
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  async function run() {
    setBusy(true)
    setError('')
    setResult(null)
    try {setResult(await api('/evaluation/workflows',{}))}
    catch (failure) {setError(failure.message)}
    finally {setBusy(false)}
  }
  const stepLabels = {...TRACE_NAMES,human_approval:'담당자 승인',inventory_recheck:'가용 재고 재확인',
    audit_event:'감사 기록',weekly_activity:'이번 주 실적 집계',policy_retrieval:'규정 근거 조회',
    simulated_timeout:'응답 시간 초과 재현',rules_fallback:'규칙 기반 후속 조치'}
  return <section className="panel table-panel" aria-busy={busy}>
    <PanelTitle icon={ShieldCheck} title="업무 판단 검증"
      action={<button className="primary" disabled={busy} onClick={run}>{busy?'검증 중…':'검증 실행'}</button>}/>
    <p className="table-note">가상 사례를 실행해 처리 경로, 적용 규정, 재고 수량, 오류 시 대체 동작을 비교합니다.</p>
    {error && <p className="weekly-feedback" role="alert">{error}</p>}
    {result && <>
      <p className="table-note" role="status">{result.cases.length}건 중 {result.passed}건 통과</p>
      <div className="verification-cases">{result.cases.map(item=><details key={item.title} className="weekly-action" open={!item.passed}>
        <summary><strong>{item.title}</strong><span className={item.passed?'plain-badge':'warn-text'}>{item.passed?'통과':'불일치'}</span></summary>
        <p>{item.steps.map(step=>stepLabels[step]||step).join(' → ')}</p>
        <div className="table-scroll"><table><thead><tr><th>판정 항목</th><th>기대</th><th>실제</th><th>결과</th></tr></thead>
          <tbody>{item.checks.map(check=><tr key={check.label}><td>{check.label}</td>
            <td><code>{JSON.stringify(check.expected)}</code></td><td><code>{JSON.stringify(check.actual)}</code></td>
            <td>{check.passed?'일치':'불일치'}</td></tr>)}</tbody>
        </table></div>
      </details>)}</div>
    </>}
  </section>
}

function Evaluation({measurement,canVerify}) {
  const [selected,setSelected] = useState('hybrid')
  const [onlyMisses,setOnlyMisses] = useState(false)
  const modes=measurement?.modes||{}
  const selectedMode=modes[selected]
  return <><div className="page-intro"><div><h1>검색 평가</h1><p>가상 규정 질의에서 키워드 검색과 하이브리드 검색을 비교합니다.</p></div><span className="solid-badge"><span /> {measurement?.case_count||0}개 평가 질의</span></div>
    {canVerify && <WorkflowChecks/>}
    <section className="panel table-panel"><PanelTitle icon={FlaskConical} title="검색 성능 비교" action={<span className="plain-badge">{measurement?.vector_backend} 벡터 연산</span>}/>
      <div className="table-scroll"><table><thead><tr><th>검색 방식</th><th>Hit@1</th><th>Hit@3</th><th>MRR@3</th><th>근거 없는 질의 보류</th><th>권한 위반 / 구버전</th></tr></thead>
      <tbody>{Object.entries(modes).map(([name,value])=><tr key={name}><td><strong>{name==='hybrid'?'하이브리드':'키워드'}</strong></td><td>{value.hit_at_1}/{value.answerable}</td><td>{value.hit_at_3}/{value.answerable}</td><td>{value.mrr_at_3.toFixed(3)}</td><td>{value.abstained}/{value.unanswerable}</td><td>{value.restricted_results} / {value.wrong_version_results}</td></tr>)}</tbody></table></div>
      <p className="table-note">Hit@3는 상위 3개 결과에 정답 근거가 포함된 질의 수입니다. 이 지표는 검색 결과를 평가합니다.</p>
    </section>
    {selectedMode && <section className="panel table-panel">
      <PanelTitle icon={Activity} title="질의별 결과" action={<div className="filters"><label className="checkbox"><input type="checkbox" checked={onlyMisses} onChange={e=>setOnlyMisses(e.target.checked)}/>실패만</label><select aria-label="평가 방식" value={selected} onChange={e=>setSelected(e.target.value)}><option value="hybrid">하이브리드</option><option value="lexical">키워드</option></select></div>}/>
      <div className="table-scroll"><table><thead><tr><th>질의</th><th>그룹</th><th>정답 근거</th><th>결과</th></tr></thead><tbody>{selectedMode.cases.filter(row=>!onlyMisses||(row.ref?!row.rank:!row.abstained)).map(row=><tr key={row.q}><td>{row.q}</td><td>{row.group}</td><td><code>{row.ref||'—'}</code></td><td>{row.ref?(row.rank?<span className="plain-badge">{row.rank}위</span>:<span className="warn-text">찾지 못함</span>):(row.abstained?'보류':'결과 있음')}</td></tr>)}</tbody></table></div>
    </section>}
  </>
}

function App() {
  const [page,setPage] = useState(urlPage)
  const [actor,setActor] = useState(null)
  const [health,setHealth] = useState(null)
  const [snapshot,setSnapshot] = useState({requests:[],inventory:[],policies:[],events:[],choices:{items:{},sites:{}}})
  const [detail,setDetail] = useState(null)
  const [reportWeek,setReportWeek] = useState('')
  const [reviewEdit,setReviewEdit] = useState(null)
  const [measurement,setMeasurement] = useState(null)
  const [busy,setBusy] = useState(false)
  const [flash,setFlash] = useState(null)
  const [mobile,setMobile] = useState(false)
  const [switching,setSwitching] = useState(false)

  async function refresh() {
    const [requests,inventory,knowledge,events,choices] = await Promise.all([
      api('/requests'),api('/inventory'),api('/knowledge'),api('/audit'),api('/choices'),
    ])
    setSnapshot({requests,inventory,policies:knowledge.documents,events,choices})
  }
  useEffect(()=>{
    let active = true
    async function boot() {
      try {
        const available = await api('/health')
        if (!active) return
        setHealth(available)
        let user
        try {user = await api('/me')} catch (error) {
          if (error.status!==401) throw error
          user = await api('/demo/session',{persona:'requester'})
        }
        if (!active) return
        setActor(user)
        await refresh()
      } catch (error) {if(active)setFlash({kind:'error',text:error.message})}
    }
    boot()
    const onHash=()=>setPage(urlPage())
    window.addEventListener('hashchange',onHash)
    return ()=>{active=false;window.removeEventListener('hashchange',onHash)}
  },[])
  useEffect(()=>{
    if (actor && page==='evaluation' && !measurement) {
      api('/evaluation').then(setMeasurement).catch(error=>setFlash({kind:'error',text:error.message}))
    }
  },[actor,page,measurement])

  function open(next) {
    setPage(next)
    location.hash=next
    setMobile(false)
    window.scrollTo({top:0,behavior:'instant'})
  }
  async function perform(operation, message) {
    setFlash(null)
    setBusy(true)
    try {
      const result = await operation()
      await refresh()
      if (message) setFlash({kind:'success',text:message})
      return result
    } catch (error) {setFlash({kind:'error',text:error.message});return null}
    finally {setBusy(false)}
  }
  async function switchRole(event) {
    setSwitching(true)
    setFlash(null)
    setDetail(null)
    setReportWeek('')
    setReviewEdit(null)
    try {
      const updated = await api('/demo/session',{persona:event.target.value})
      setActor(updated)
      await refresh()
      open(updated.role==='reviewer'?'requests':'overview')
    } catch (error) {setFlash({kind:'error',text:error.message})}
    finally {setSwitching(false)}
  }
  async function openDetail(id) {
    try {
      setDetail(await api('/requests/'+id))
      if (page!=='requests') open('requests')
    } catch(error) {setFlash({kind:'error',text:error.message})}
  }
  async function review(id,approve,note) {
    const result = await perform(()=>api('/requests/'+id+'/decision',{approve,note}), '검토 결과가 기록되었습니다.')
    if (result) await openDetail(id)
  }
  async function confirmReceipts(csv) {
    const result = await api('/receipts/confirm',{csv_text:csv})
    if (result.confirmed_count) {
      setDetail(null)
      await refresh()
    }
    return result
  }
  const currentNav = useMemo(()=>NAV.find(([id])=>id===page),[page])
  return <div className="shell">
    <aside className={'sidebar'+(mobile?' mobile-open':'')}>
      <a href="#overview" className="brand" onClick={e=>{e.preventDefault();open('overview')}}><div className="brand-icon"><SquareStack size={24}/></div><div><strong>Ops Workbench</strong><span>사내 운영 지원</span></div></a>
      <nav aria-label="메인 메뉴">{NAV.filter(([id])=>actor?.role==='reviewer'||!REVIEWER_PAGES.includes(id)).map(([id,label,Icon])=><a key={id} href={'#'+id} onClick={event=>{event.preventDefault();open(id)}} aria-current={id===page?'page':undefined}><Icon size={18}/><span>{label}</span>{id===page&&<ChevronRight size={15} className="nav-arrow"/>}</a>)}</nav>
      <div className="sidebar-foot"><div className="environment"><span className="environment-icon"><Activity size={16}/></span><div><strong>포트폴리오 데모</strong><span>{health?.database||'연결 확인 중'} · 가상 데이터</span></div></div></div>
    </aside>
    {mobile&&<button className="overlay" aria-label="메뉴 닫기" onClick={()=>setMobile(false)}/>}
    <div className="content-shell">
      <header className="topbar"><div className="crumb"><button className="icon-btn mobile-menu" aria-label="메뉴 열기" onClick={()=>setMobile(true)}><Menu size={21}/></button><span>운영 지원</span><ChevronRight size={15}/><strong>{currentNav[1]}</strong></div>
        {actor && <div className="profile"><div className="avatar">{actor.name.slice(0,1)}</div><div><strong>{actor.name}</strong><select value={actor.role==='reviewer'?'reviewer':'requester'} onChange={switchRole} disabled={switching||busy} aria-label="데모 역할 전환"><option value="requester">신청자</option><option value="reviewer">운영 승인자</option></select></div></div>}</header>
      <main>
      {flash && <div role={flash.kind==='error'?'alert':'status'} className={'flash '+flash.kind}><span>{flash.text}</span><button aria-label="알림 닫기" className="icon-btn" onClick={()=>setFlash(null)}><X size={16}/></button></div>}
      {!actor ? <div className="panel"><Empty icon={CircleHelp} title="데모 연결 중">연결 상태를 확인하고 있습니다.</Empty></div> :
      <>
        {page==='overview' && <Overview key={actor.role} actor={actor} {...snapshot} busy={busy} open={open} flash={flash} onDetail={openDetail}
          onAnalyze={payload=>perform(()=>api('/requests',payload))} onSubmit={id=>perform(()=>api('/requests/'+id+'/submit',{}),'요청을 제출했습니다. 운영 승인자 역할에서 검토할 수 있습니다.')}/>}
        {page==='requests' && <Requests actor={actor} choices={snapshot.choices} rows={snapshot.requests} detail={detail} onDetail={openDetail} review={review} busy={busy} open={open}/>}
        {page==='receipts' && (actor.role==='reviewer' ? <ReceiptIntake
          onPreview={csv=>api('/receipts/preview',{csv_text:csv})} onConfirm={confirmReceipts}/> :
          <section className="panel"><Empty icon={ShieldCheck} title="운영 승인자 전용">우측 상단에서 운영 승인자로 전환해 주세요.</Empty></section>)}
        {page==='inventory' && <Inventory rows={snapshot.inventory}/>}
        {page==='knowledge' && <Knowledge docs={snapshot.policies} actor={actor} onPublish={payload=>perform(()=>api('/knowledge/documents',payload),'현행 검색 문서에 등록했습니다.')}/>}
        {page==='audit' && <Audit events={snapshot.events} onDetail={openDetail}/>}
        {page==='weekly' && (actor.role==='reviewer' ? <WeeklyReport week={reportWeek} onWeek={setReportWeek} onDetail={openDetail} reviewEdit={reviewEdit} onReviewEdit={setReviewEdit}/> : <section className="panel"><Empty icon={ShieldCheck} title="운영 승인자 전용">우측 상단에서 운영 승인자로 전환해 주세요.</Empty></section>)}
        {page==='evaluation' && <Evaluation measurement={measurement} canVerify={actor.role==='reviewer'}/>}
      </>}
      </main>
      <footer><span>Ops Workbench</span><span>{health?.provider||'모델 확인 중'} <ArrowDownRight size={13}/></span></footer>
    </div>
  </div>
}

createRoot(document.getElementById('root')).render(<App/>)
