import {useCallback, useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Copy, GitBranch, Package, RefreshCw} from 'lucide-react'
import '@pycnocline/ui/core.css'
import {installMotion} from '@pycnocline/ui/motion'
import {Screen, ScreenAction} from './ui/Screen'
import {List, ListRow} from './ui/List'
import {Skeleton, EmptyState} from './ui/Feedback'
import {Notice} from './ui/Notice'
import {Button} from './ui/Button'
import {toast, Toaster} from './ui/Toast'
import './app.css'

type Version = {version: string; buildVersion: string; minOSVersion?: string; date: string; size: number; downloadURL: string}
type App = {name: string; bundleIdentifier: string; developerName: string; localizedDescription: string; website: string; iconURL: string; versions: Version[]}
type Source = {name: string; apps: App[]}
const sourceURL = new URL('source.json', window.location.href).href
const directURL = new URL('direct.json', window.location.href).href
const repoURL = 'https://github.com/Pycnocline/sidefeed'

const density = matchMedia('(max-width: 600px)')
function applyDensity() { document.documentElement.dataset.density = density.matches ? 'comfortable' : 'compact' }
applyDensity()
density.addEventListener('change', applyDensity)
installMotion()

function safeURL(value: string) {
  try { const u = new URL(value); return u.protocol === 'https:' ? u.href : undefined } catch { return undefined }
}
function formatSize(size: number) { return new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2}).format(size / 1000000) + ' MB' }
function formatDate(value: string) { return new Intl.DateTimeFormat('zh-CN', {dateStyle: 'medium'}).format(new Date(value)) }

function SideFeed() {
  const [source, setSource] = useState<Source | null>(null)
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(true)
  const [expanded, setExpanded] = useState<string | null>(null)
  const load = useCallback(async () => {
    setLoading(true); setError(false)
    try {
      const response = await fetch(sourceURL, {cache: 'no-cache'})
      if (!response.ok) throw new Error(String(response.status))
      const value = await response.json()
      if (!Array.isArray(value.apps)) throw new Error('Invalid source')
      setSource(value)
    } catch { setError(true) } finally { setLoading(false) }
  }, [])
  useEffect(() => { void load() }, [load])

  async function copy(url = sourceURL) {
    try { await navigator.clipboard.writeText(url); toast.success('已复制源地址') }
    catch { toast.error('复制失败，可长按源地址手动复制') }
  }

  return <Screen chrome="window" width="wide" title="SideFeed" titleAs="h1" subtitle="iOS IPA 聚合源"
    leading={<img className="ui-avatar feed-mark" data-shape="square" src="./icons/sidefeed.png" alt="" />}
    tools={[{label:'刷新', icon:<RefreshCw aria-hidden />, onClick:()=>void load(), disabled:loading}, {label:'GitHub 仓库', icon:<GitBranch aria-hidden />, onClick:()=>window.open(repoURL, '_blank', 'noopener,noreferrer')}]}>
    <main className="feed-content">
      <section className="feed-section" aria-labelledby="source-title">
        <h2 id="source-title" className="ui-title-3">订阅软件源</h2>
        <p className="ui-callout ui-secondary">聚合第三方 GitHub Releases 发布的 IPA，每 30 分钟同步并检查下载线路。</p>
        <List label="订阅地址">
          <ListRow title={<span className="feed-source-address">{sourceURL}</span>} subtitle="自动选择下载线路" wrap />
          <ListRow title="复制直连备用源" subtitle="跳过第三方加速服务" action icon={<Copy aria-hidden/>} onClick={()=>void copy(directURL)} />
        </List>
        <div className="feed-links">
          <a className="ui-link" href={'sidestore://source?url='+encodeURIComponent(sourceURL)}>SideStore</a>
          <a className="ui-link" href={'livecontainer://source?url='+encodeURIComponent(sourceURL)}>LiveContainer</a>
          <a className="ui-link" href={'altstore://source?url='+encodeURIComponent(sourceURL)}>AltStore</a>
        </div>
      </section>
      <section className="feed-section" aria-labelledby="apps-title" aria-busy={loading}>
        <div className="feed-heading">
          <h2 id="apps-title" className="ui-title-3">收录应用</h2>
          {source && <span className="ui-footnote ui-secondary ui-num">{source.apps.length} 个</span>}
        </div>
        {error && <Notice tone="danger" title="软件源加载失败" actions={<Button size="small" onClick={()=>void load()}>重试</Button>}>检查网络连接后重试。</Notice>}
        {loading && !source ? <Skeleton label="正在加载应用" rows={3}/> :
          source?.apps.length ? <List label="IPA 应用">
            {source.apps.map(app=>{
              const v=app.versions[0], open=expanded===app.bundleIdentifier
              if (!v) return null
              return <ListRow key={app.bundleIdentifier} title={app.name}
                subtitle={<>{app.developerName} · <span className="ui-num">{v.version} · {formatSize(v.size)}</span></>}
                icon={<img className="ui-avatar feed-app-icon" data-shape="square" src={safeURL(app.iconURL)} alt=""/>}
                expanded={open} onClick={()=>setExpanded(open ? null : app.bundleIdentifier)}
                wrap details={<div className="feed-details">
                  <p className="ui-callout">{app.localizedDescription}</p>
                  <dl className="ui-facts" data-layout="grid">
                    <div><dt>版本</dt><dd className="ui-num">{v.version} ({v.buildVersion})</dd></div>
                    <div><dt>发布日期</dt><dd className="ui-num">{formatDate(v.date)}</dd></div>
                    <div><dt>最低系统</dt><dd>{v.minOSVersion ? 'iOS '+v.minOSVersion : '未声明'}</dd></div>
                    <div><dt>大小</dt><dd className="ui-num">{formatSize(v.size)}</dd></div>
                    <div><dt>下载线路</dt><dd>{new URL(v.downloadURL).hostname}</dd></div>
                  </dl>
                  <div className="feed-details-actions">
                    <a className="ui-link" href={safeURL(v.downloadURL)}>下载 IPA</a>
                    <a className="ui-link" href={safeURL(app.website)} target="_blank" rel="noreferrer">上游项目</a>
                  </div>
                </div>} />
            })}
          </List> : !error && <EmptyState icon={<Package aria-hidden/>} title="暂无应用" description="应用收录后将在这里显示。"/>}
      </section>
      <footer className="ui-footnote ui-secondary">仅索引公开发布的 IPA，不重新托管安装包。第三方加速服务的可用性因网络而异。<br/><a className="ui-link" href={repoURL}>项目仓库</a> · <a className="ui-link" href={sourceURL}>源 JSON</a></footer>
    </main>
    <ScreenAction primary label="复制源地址" icon={<Copy aria-hidden/>} onClick={()=>void copy()}/>
    <Toaster />
  </Screen>
}
createRoot(document.getElementById('root')!).render(<SideFeed/>)