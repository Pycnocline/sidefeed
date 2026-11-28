import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import {readFile} from 'node:fs/promises'
import {resolve, extname} from 'node:path'
import {chromium} from 'playwright'
import {audit} from '@pycnocline/ui/audit'

const repo = resolve(process.cwd(), '..')
const source = JSON.parse(await readFile(resolve(repo, 'source.json'), 'utf8'))
const types = {'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.json':'application/json','.png':'image/png'}
const server = createServer(async (req,res) => {
  const rel = new URL(req.url,'http://localhost').pathname.replace(/^\/sidefeed\//,'')
  const file = resolve(repo, ['source.json','direct.json'].includes(rel) || rel.startsWith('icons/') ? rel : 'site/'+(rel || 'index.html'))
  if (!file.startsWith(repo+'/')) {res.writeHead(403).end(); return}
  try {res.writeHead(200,{'Content-Type':types[extname(file)]||'application/octet-stream'}).end(await readFile(file))}
  catch {res.writeHead(404).end()}
})
await new Promise(r=>server.listen(0,'127.0.0.1',r))
const url = 'http://127.0.0.1:'+server.address().port+'/sidefeed/'
const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH || undefined,args:['--no-sandbox']})
try {
  for (const [width,height] of [[390,844],[1280,800]]) {
    for (const colorScheme of ['light','dark']) {
      const page = await browser.newPage({viewport:{width,height},colorScheme,permissions:['clipboard-read','clipboard-write']})
      const errors=[]
      page.on('pageerror',e=>errors.push(String(e)))
      await page.route('https://pycnocline.github.io/sidefeed/icons/**', async route=>{
        const name=new URL(route.request().url()).pathname.split('/').at(-1)
        await route.fulfill({path:resolve(repo,'icons',name),contentType:'image/png'})
      })
      await page.goto(url)
      await page.getByRole('heading',{name:'收录应用'}).waitFor()
      if(source.apps.length) await page.getByRole('button',{name:new RegExp(source.apps[0].name)}).waitFor()
      await page.getByRole('button',{name:'复制源地址'}).click()
      assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),url+'source.json')
      await page.getByRole('button',{name:/复制直连备用源/}).click()
      assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),url+'direct.json')
      await page.getByRole('button',{name:'刷新'}).click()
      if(source.apps.length) await page.getByRole('button',{name:new RegExp(source.apps[0].name)}).waitFor()
      assert.equal(await page.locator('a[href^="livecontainer://source?url="]').count(),1)
      assert.deepEqual(await audit(page),[])
      const rows = page.getByRole('list',{name:'IPA 应用'})
      if(source.apps.length) {
        assert.equal(await rows.getByRole('button').count(), source.apps.length)
        await page.getByText(source.apps.length+' 个',{exact:true}).waitFor()
      }
      for(const app of source.apps){
        await page.getByRole('button',{name:new RegExp(app.name)}).click()
        await page.getByRole('link',{name:'下载 IPA'}).waitFor()
        assert.equal(await page.getByRole('link',{name:'下载 IPA'}).getAttribute('href'),app.versions[0].downloadURL)
        assert.deepEqual(await audit(page),[])
        await page.getByRole('button',{name:new RegExp(app.name)}).click()
      }
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
      assert.deepEqual(errors,[])
      console.log(width+'x'+height+' '+colorScheme+': PASS')
      await page.close()
    }
  }
} finally {await browser.close();await new Promise(r=>server.close(r))}
