import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { preview } from 'vite'

const api = createServer((req, res) => {
  const status = req.url === '/api/v1/status' ? 503 : 404
  res.writeHead(status, { 'Content-Type': 'application/json' })
  res.end(JSON.stringify({ error: { code: status === 503 ? 'NOT_READY' : 'NOT_FOUND' }, request_id: 'example' }))
})
await new Promise(resolve => api.listen(0, '127.0.0.1', resolve))
let site
try {
  process.env.API_PROXY_TARGET = `http://127.0.0.1:${api.address().port}`
  site = await preview({ preview: { host: '127.0.0.1', port: 0 } })
  const base = `http://127.0.0.1:${site.httpServer.address().port}`
  for (const path of ['/admin', '/s/example', '/screen/1']) {
    const res = await fetch(base + path, { headers: { Accept: 'text/html' } })
    assert.equal(res.status, 200)
    assert.match(await res.text(), /<div id="app">/)
  }
  for (const [path, status, code] of [['/status', 503, 'NOT_READY'], ['/missing', 404, 'NOT_FOUND']]) {
    const res = await fetch(`${base}/api/v1${path}`, { headers: { Accept: 'text/html' } })
    assert.equal(res.status, status)
    assert.equal((await res.json()).error.code, code)
  }
  console.log('三个页面刷新、同源 API 503 和 JSON 404 检查通过')
} finally {
  await site?.close()
  api.close()
}
