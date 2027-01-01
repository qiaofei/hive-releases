// A local view of the same goal as wf. Never parse model output as markup or an action.
window.hiveGoals = ({ state, el, request, show, dialog, select, changed, follow = () => '' }) => {
  const title = () => state.board?.flowPolicy ? '本机目标' : '本机跟进'
  const labels = { ready: '准备中', working: '推进中', waiting: '待新证据', paused: '已暂停', exhausted: '已到上限',
    blocked: '需核对', uncertain: '回执待核对', stopped: '已停止', met: '已达标', stale: '历史结论', closed: '已结束' }
  const steps = { working: '核验中', accepted: '独立复核通过', cancelled: '已取消', blocked: '未通过',
    superseded: '原件已更新', stopped: '保护条件触发', unverified: '原回执待核对' }
  const small = text => el('small', 'hint', text)
  const prose = text => el('div', 'goal-prose', text)
  const fold = (title, ...children) => el('details', '', el('summary', '', title), ...children)
  const button = (label, go, cls = 'secondary') => {
    const b = el('button', cls, label)
    b.type = 'button'
    b.onclick = go
    return b
  }
  const input = (name, hint, rows, maxLength) => {
    const field = el('textarea')
    Object.assign(field, { name, placeholder: hint, rows, maxLength })
    return field
  }
  const time = seconds => new Date(seconds * 1000).toLocaleString('zh-CN', {
    month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false
  })

  function open(expected) {
    const { key, name, branch } = state.project
    let data, timer, expiry, pending
    const paths = new Map()
    const main = el('div', 'goal-body', small('正在读取本机目标…'))
    const error = el('div', 'bad')
    error.setAttribute('role', 'alert')
    const box = el('div', 'goals', el('div', 'tools', el('h2', 'fill', title()),
      button('刷新', () => load()), button('返回', () => dialog.close(), 'link')),
    small(name + ' · ' + branch), error, main)
    show(box)
    dialog.addEventListener('close', () => {
      clearTimeout(timer)
      clearTimeout(expiry)
      if (state.board?.work && state.project?.key === key && state.page === 'desk' && !state.busy) changed()
    }, { once: true })
    const current = () => dialog.open && dialog.contains(box) && state.project?.key === key
    const reading = () => document.hidden || main.querySelector('details[open]') || main.contains(document.activeElement)

    function later() {
      clearTimeout(timer)
      const g = data?.goal
      const watching = g?.running || g?.trials?.some(t => t.state === 'running')
      if (current() && watching) {
        timer = setTimeout(() => {
          if (reading()) later()
          else load('goal', {}, true)
        }, g.phase === 'working' || g.phase === 'ready' ? 4000 : 15000)
      }
    }

    async function load(op = 'goal', extra = {}, quiet = false, target = null) {
      // Pause and other explicit actions take priority over a slow read. Never replay a write.
      const read = ['goal', 'goal-show', 'goal-plan'].includes(op)
      if (!current() || pending && (!pending.read || read && !pending.quiet)) return
      const call = { read, quiet }
      pending = call
      const g = data?.goal
      clearTimeout(timer)
      if (!quiet) {
        error.textContent = ''
        box.setAttribute('aria-busy', 'true')
        box.toggleAttribute('data-writing', !read)
      }
      try {
        // Orca checks the structured payload before JSON can omit undefined values.
        const goalId = g?.id ?? g?.after
        const reply = await request(op, {
          ...(goalId !== undefined && { goalId }),
          ...(g?.revision !== undefined && { revision: g.revision }),
          confirm: !read, ...extra
        })
        if (!current() || call !== pending) return
        if (op === 'goal-show') return evidence(target, reply.turn)
        if (op === 'goal-plan') return target.replaceChildren(prose(reply.plan))
        if (op !== 'goal-start' && expected && expected !== reply.goal.id) {
          main.replaceChildren(small('这条跟进已更换。请返回「助理在办」核对最新记录。'))
          data = undefined
          return
        }
        expected = reply.goal.id
        if (quiet && reading()) return
        if (quiet && g.phase === reply.goal.phase && g.revision === reply.goal.revision &&
            g.running === reply.goal.running && g.reason === reply.goal.reason &&
            JSON.stringify(g.trials) === JSON.stringify(reply.goal.trials)) return
        const editing = op === 'goal' && main.querySelector('[name=text]') &&
          (g?.id ?? g?.after) === (reply.goal.id ?? reply.goal.after)
        data = reply
        if (data.goal.phase === 'elsewhere') main.replaceChildren(prose(data.goal.reason), small(data.goal.branch))
        else if (data.goal.phase === 'empty' || (editing && data.goal.phase === 'closed')) compose(editing)
        else render(data.goal)
      } catch (e) {
        if (!current() || call !== pending) return
        if (!data) main.replaceChildren()
        error.textContent = e.message
        if (!quiet) error.scrollIntoView({ block: 'nearest' })
      } finally {
        if (call === pending) {
          box.removeAttribute('aria-busy')
          box.removeAttribute('data-writing')
          pending = undefined
          later()
        }
      }
    }

    function compose(restore = false) {
      const text = input('text', '例如，让新用户第一次导入时少求助', 3, 2000)
      const criteria = input('criteria', '怎样算有效？哪些结果不能变差？哪些决定留给你？', 3, 4000)
      const note = input('note', '可粘贴一段已脱敏的反馈或产品说明', 4, 12000)
      const minutes = select('观察时间', [['30', '30 分钟'], ['240', '4 小时'], ['480', '8 小时'], ['1440', '24 小时']], '480')
      const choices = el('div', 'goal-choices')
      const before = name => restore ? main.querySelector('[name="' + name + '"]') : null
      for (const field of [text, criteria, note, minutes]) field.value = before(field.name)?.value ?? field.value
      const chosen = restore ? [...main.querySelectorAll('.goal-choices :checked')].map(n => n.value) : []
      for (const [id, path] of Object.entries(data.materials)) paths.set(id, path)
      const missing = chosen.filter(id => !Object.hasOwn(data.materials, id))
      for (const id of [...Object.keys(data.materials), ...missing]) {
        const check = el('input')
        Object.assign(check, { type: 'checkbox', value: id, checked: chosen.includes(id) })
        const label = paths.get(id) + (id === 'inbox' ? '/ 下的文本材料（含后续新增）' : '')
        choices.append(el('label', '', check, label + (missing.includes(id) ? '（暂缺）' : '')))
      }
      const below = el('input')
      Object.assign(below, { type: 'number', name: 'below', min: '1', max: '100', step: '1',
        placeholder: '留空则不用', value: before('below')?.value || '' })
      const measure = (data.measure || below.value) && el('div', 'goal-measure',
        el('label', 'field', '固定判据 · 观测比例严格低于（%）', below),
        small(data.measure ? '填写后读取 ' + data.measure + '，把计数、版本、窗口和保护条件交给模型复核。其他材料未变时，也会提供上轮通过稿对应的完整观测作对照。'
          : 'workflow/outcome.json 暂缺，恢复文件后刷新，或清空数值取消固定判据。'))
      const blocked = () => [...choices.querySelectorAll(':checked')].some(n => missing.includes(n.value)) ||
        (!data.measure && below.value !== '')
      const warn = () => {
        details.open = true
        error.textContent = '所选材料或观测文件暂缺。请恢复后刷新，或取消相应选择再提交。'
      }
      const submit = button('交给团队', () => {
        if (!text.value.trim()) return text.focus()
        if (blocked()) return warn()
        if (measure && !below.checkValidity()) {
          details.open = true
          return below.reportValidity()
        }
        load('goal-start', { text: text.value, criteria: criteria.value, note: note.value,
          ...(measure && below.value !== '' && { below: below.valueAsNumber }),
          minutes: Number(minutes.value), materials: [...choices.querySelectorAll(':checked')].map(n => n.value) })
      }, 'primary')
      const details = fold('判据与材料（可选）', el('label', 'field', '效果判据和边界', criteria),
        el('label', 'field', '补充材料', note), choices,
        small('只读取选中的材料。可在项目中建 workflow/goal-inputs/，放入 md、txt、csv、tsv 或 json 文件。'),
        measure || null)
      details.open = Boolean(restore && main.querySelector('details[open]'))
      if (blocked()) warn()
      main.replaceChildren(el('label', 'field', '你想改变什么？', text),
        details,
        el('label', 'field', '观察时间', minutes),
        el('div', 'goal-terms', '会将目标和所选材料交给项目配置的模型。最多 3 轮，每轮含复核和一次返工，最多 4 次调用。没有新证据就等待。只交本机内部稿，不启动开发或发布。'),
        submit, small('需要岗位持续跟进时，告诉助理要核对的资料、停止条件、期限和轮数。'))
      text.focus()
    }

    function evidence(target, turn) {
      target.replaceChildren(...turn.sources.map(s => {
        const rows = turn.rows?.[s.name]
        return fold(s.name, rows && small('本轮新增记录 · 表头后第 ' + rows.join('、') + ' 条'), prose(s.text))
      }))
      for (const call of turn.calls) {
        const stamp = [call.role === 'author' ? '起草' : '独立复核', call.usage?.model, time(call.started)].filter(Boolean).join(' · ')
        target.append(fold(stamp, small('请求 ' + call.id), call.late && small('已叫停，仅存档。'), prose(call.error || (call.reply
          ? Object.values(call.reply).filter(v => typeof v === 'string' && v).join('\n\n') : '尚无有效回执'))))
      }
    }

    function render(g) {
      const r = g.result
      const authorized = []
      const limited = (...args) => {
        const control = button(...args)
        authorized.push(control)
        return control
      }
      const live = ['ready', 'working', 'waiting'].includes(g.phase)
      const newest = g.current && !['working', 'ready', 'closed', 'paused'].includes(g.phase)
      const longReason = g.reason.length > 140
      const badge = el('span', 'goal-phase ' + g.phase, labels[g.phase])
      const reason = small(longReason ? g.reason.match(/^.{1,110}?[。！？]/u)?.[0] || g.reason.slice(0, 110) + '…' : g.reason)
      const responsible = g.responsibility
      const hero = el('section', 'goal-hero', el('div', 'tools', el('h3', 'fill',
        responsible ? '持续职责 · ' + responsible.name : '目标'), badge), prose(g.text), reason)
      if (responsible) hero.append(small(g.history.length + '/' + g.budget + ' 轮 · ' + time(g.until) + ' 到期 · 仅交内部稿'))
      if (longReason) hero.append(fold('查看完整原因', prose(g.reason)))
      main.replaceChildren(hero)
      const last = g.history.at(-1)
      const measured = last?.signal
      if (g.measure) {
        hero.append(small('固定判据 · 严格低于 ' + g.below + '% · ' + g.measure))
        if (measured?.status) {
          const verdict = { met: '数值过线', continue: '数值未过线', wait: '缺少完整观测', stop: '保护条件恶化' }
          const counts = measured.count != null && measured.total != null ? measured.count + '/' + measured.total : ''
          hero.append(small(['末轮记录', counts, verdict[measured.status], measured.version, measured.window].filter(Boolean).join(' · ')))
        }
      }
      if (r.number) {
        main.append(el('h3', 'goal-result', (newest ? '结果' : '上次通过的结果') + ' · 第 ' + r.number + ' 轮'),
          prose(r.summary), fold('查看内部交件', prose(r.artifact)),
          fold('为什么这样做', ...[['原件依据', r.evidence], ['取舍', r.hypothesis], ['反例', r.counterexample],
            ['独立复核', r.review]].map(([title, text]) => el('div', '', el('h3', '', title), prose(text)))))
        if (newest) {
          if (r.next.length > 160) main.append(fold('下一步与复验办法', prose(r.next)))
          else main.append(el('h3', '', '下一步'), prose(r.next))
        }
        const basis = g.measure ? measured?.status === 'continue' : g.criteria?.trim() && last?.materials?.length
        if (newest && live && basis && r.number === g.history.length && r.outcome === 'continue' && !g.pending.length && !r.question &&
            !g.trials?.some(t => t.turn === r.number)) {
          const slot = el('div')
          slot.append(limited('查看版本草案', () => load('goal-plan', {}, false, slot)))
          main.append(slot)
        }
      }
      for (const t of [...(g.trials || [])].reverse()) {
        const descriptions = {
          running: '正在演练，仅在本机副本中开发和验收。',
          stopped: '演练已停，未确认候选。请用 wf status 查看原任务。',
          unverified: '原件、进程或回执无法核实，请保留现场。',
          candidate: '当时的独立验收通过，演练只保留候选。产品效果仍须另验。'
        }
        const item = el('section', 'goal-hero', el('h3', '', '本机演练 · 第 ' + t.turn + ' 轮' + (t.task ? ' · ' + t.task : '')),
          small(descriptions[t.state]))
        if (t.state === 'candidate') {
          item.append(fold('查看候选提交', small('独立验收 ' + t.attempts + ' 次'), prose(t.head), prose(t.ref)))
        }
        main.append(item)
      }
      for (const q of g.pending) {
        const entry = el('section', 'goal-question', el('h3', '', '留给你决定 · 第 ' + q.turn + ' 轮'), prose(q.text))
        if (q.unverified) entry.append(small('原问题的回执缺失或不符，请先核对本轮原件。'))
        else if (newest && ['waiting', 'exhausted', 'met', 'stopped'].includes(g.phase)) {
          const answer = input('answer', '仅记录在这个问题下，不触发执行或授权', 2, 2000)
          entry.append(fold('回答这一次', el('label', 'field', '本次决定', answer),
            limited('记录决定', () => answer.value.trim() ? load('goal-answer', { question: q.id, note: answer.value }) : answer.focus())))
        }
        main.append(entry)
      }
      const calls = g.history.flatMap(h => h.calls)
      const costs = calls.map(c => c.usage?.cost_usd).filter(Number.isFinite)
      const cost = costs.length ? ' · 有报价的 ' + costs.length + ' 次共 $' + costs.reduce((a, b) => a + b, 0).toFixed(3) : ''
      const log = fold('原件与过程 · ' + g.history.length + '/' + g.budget + ' 轮 · ' + g.calls + ' 个请求',
        small((responsible ? '职责 ' : '目标 ') + g.id + ' · ' + g.branch + ' · ' + time(g.until) + ' 到期' + cost),
        prose(g.criteria || '未指定效果判据'), small(g.sources.join('、') || '未选择项目文件'))
      for (const q of g.questions.filter(q => q.answer)) {
        log.append(fold('第 ' + q.turn + ' 轮 · 仅本次决定', prose(q.text), prose(q.answer)))
      }
      for (const h of [...g.history].reverse()) {
        const slot = el('div', 'goal-receipts')
        slot.append(button('查看本轮原件与回执', () => load('goal-show', { turn: h.number }, false, slot), 'link'))
        log.append(el('section', '', el('h3', '', '第 ' + h.number + ' 轮 · ' + steps[h.state]),
          h.fresh && small('新证据 · ' + h.fresh.join('、')), h.reason && small(h.reason),
          h.signal.status && prose(JSON.stringify(h.signal)), slot))
      }
      main.append(log)
      if (live) {
        const note = input('note', '仅用于这个目标，不更改判据和授权', 3, 12000)
        const submit = limited('交给团队核对', () => note.value.trim() ? load('goal-note', { note: note.value }) : note.focus(), 'primary')
        main.append(fold('补充证据', el('label', 'field', '这次补充', note), submit))
      }
      const tools = el('div', 'tools')
      if (g.phase === 'paused') tools.append(limited('恢复', () => load('goal-resume'), 'primary'))
      if (live || g.phase === 'uncertain') tools.append(button('暂停', () => load('goal-pause')))
      if (!g.running && (live || g.phase === 'uncertain')) tools.append(limited('核对并继续', () => load('goal-run')))
      if (g.phase !== 'closed') tools.append(follow(g))
      if (g.phase === 'closed') tools.append(button('提出新目标', () => compose(), 'primary'))
      else tools.append(button(responsible ? '结束职责' : '结束目标', () => {
        tools.replaceChildren(small('结束后停止跟进，已有记录仍保留。'),
          button('取消', () => render(g)), button('确认结束', () => load('goal-close'), 'primary'))
      }, 'link'))
      main.append(tools)

      // Do not replace an open artifact, selection or unsent answer when the clock runs out.
      clearTimeout(expiry)
      if ((live || authorized.length || g.current || g.phase === 'exhausted') && Number.isFinite(g.until)) {
        const markPast = () => {
          if (!current() || !main.contains(hero)) return
          const left = g.until * 1000 - Date.now()
          if (left > 0) {
            expiry = setTimeout(markPast, left + 50)
            return
          }
          badge.className = 'goal-phase stale'
          badge.textContent = g.phase === 'met' ? labels.stale : '已到期'
          reason.textContent = '观察已到期。以下保留交件时的记录，只供回看。'
          if (r.number) main.querySelector('.goal-result').textContent = '上次通过的结果 · 第 ' + r.number + ' 轮'
          for (const control of authorized) control.disabled = true
          if (!pending && !reading()) load('goal', {}, true)
        }
        markPast()
      }
    }
    load()
  }

  function entry() {
    const b = button(title(), () => open(), 'link')
    b.dataset.free = ''
    return b
  }
  return { entry, open }
}
