// All bound development branches in one place. Opening the page only checks local state.
window.hiveUpgrades = ({ state, library, sync, el, button, glyph, icon, request, busy, tell, show, dialog,
  top, list, footer, upgraded, jobs, progress }) => {
  const hint = text => el('p', 'hint', text)
  const title = { assistant: '助理', documents: '文档管理员', pm: '产品经理', designer: '设计师',
    planner: '技术负责人', tester: '测试负责人', tpr: 'TPR 审核人' }
  const action = { read: '保留原件', edit: '可局部适配', add: '可补缺' }
  const when = { before: '升级前必查', check: '核对适用性', notice: '提示' }
  const records = () => state.engine?.jobs || []
  const task = p => records().find(j => j.binding === p.id)
  const activeJob = p => task(p) && !task(p).closed
  const fold = (text, rows) => el('details', '', el('summary', '', text), el('ul', '', rows.map(row => el('li', '', row))))
  const checks = rows => rows.map(c => el('div', 'upgrade-check', el('strong', '', when[c.when] + ' · ' + c.version),
    el('p', '', c.why), hint(c.verify)))
  let drawPage, timer
  function watch(selected, previous) {
    if (!timer && records().some(j => j.running)) timer = setTimeout(tick, 3800)
    // A manual refresh can receive the finished receipt before the progress timer.
    const current = state.project
    // A template-only upgrade can leave the executable fingerprint unchanged.
    if (!selected || !current || (selected.key === current.key && selected.version === current.version) ||
        !['id', 'repo', 'path', 'branch'].every(key => selected[key] === current[key])) return
    const done = task(selected)
    if (done?.state === 'done' && done.version === selected.version && done.from === current.version &&
        previous?.some(job => job.id === done.id && !job.closed)) return upgraded(selected)
  }
  async function tick() {
    try {
      if (state.busy) return
      const before = records()
      const { jobs: rows } = await request('upgrade-status')
      if (state.busy || before !== records() || JSON.stringify(rows) === JSON.stringify(before)) return
      const changed = rows.filter(j => !before.some(k => k.id === j.id && k.rev === j.rev))
      if (changed.some(j => j.state === 'done')) await library.read(true)
      else state.engine.jobs = rows
      drawPage?.()
      const box = dialog.open && dialog.querySelector('[data-upgrade-report]')
      const next = box && changed.find(j => j.id === box.dataset.upgradeReport)
      if (next && !box.querySelector('textarea')) await report(next.binding, next.id, box)
      if (state.board && !state.stale && changed.some(j => j.binding === state.project?.id && (j.state !== 'done' || j.audit))) await progress()
    } catch { /* The worker retains the receipt. A manual refresh is always available. */ }
    finally { timer = null; watch() }
  }
  function track(id, job) {
    state.engine.jobs = [...records().filter(j => j.binding !== id), { ...job, binding: id }]
    watch()
    drawPage?.()
  }

  async function report(id, jobId, previous) {
    const args = { id, jobId }
    if (!previous) busy(true)
    try {
      const { job, log, plan, files, checks: reasons, name, path, retry } = await request('upgrade-report', args)
      if (previous && (!dialog.open || !previous.isConnected || previous.dataset.upgradeReport !== jobId || state.busy)) return
      const close = () => {
        dialog.close()
        if (state.board && !state.stale && id === state.project?.id) return progress()
      }
      const error = el('p', 'warn')
      const submit = async (op, fields = {}) => {
        busy(true)
        try {
          const result = await request(op, { ...args, rev: job.rev, confirm: true, ...fields })
          if (result.job) track(id, result.job)
          if (op === 'upgrade-back') return tell(result.message, 'good')
          if (op === 'upgrade-stop') {
            busy(false)
            return close()
          }
          await report(id, jobId)
        } catch (e) { error.textContent = e.message }
        finally { busy(false) }
      }
      const kind = job.audit ? '适配' : '升级'
      const version = job.automatic ? job.baseline + ' → ' + job.version + ' · 引擎已升级' :
        job.from + (job.audit ? ' · 仅文档' : ' → ' + job.version)
      const form = el('div', 'form sync-sheet upgrade-sheet',
        el('div', 'bar', el('h2', 'fill', kind + (job.closed ? '报告' : '进度')), glyph('关闭', 'close', close)),
        el('div', 'field', el('strong', '', name + ' · ' + job.branch), el('small', '', path)),
        el('div', 'flex', el('strong', 'fill', 'Hive ' + version), el('small', '', job.handler)),
        el('div', 'upgrade-check', el('strong', job.running ? 'blue' : job.closed ? 'good' : 'warn', job.status), el('p', '', job.text)))
      form.dataset.upgradeReport = job.id
      if (job.state === 'decision') {
        const answer = el('textarea')
        answer.maxLength = 1000
        answer.rows = 3
        answer.setAttribute('aria-label', '你的决定')
        answer.placeholder = '写下决定或补充依据，' + kind + '仍需通过审核'
        form.append(answer, button('回复并继续', 'primary', () => {
          if (answer.value.trim()) return submit('upgrade-answer', { text: answer.value.trim() })
          answer.focus()
        }))
      }
      if (retry) form.append(button('重新读取原会话', 'secondary', () => submit('upgrade-resume')))
      if (job.reach && !job.closed) form.append(button('回到经办会话', 'link', () => submit('upgrade-back')))
      form.append(error)
      if (plan.length) form.append(el('h3', '', '适配方案 · ' + plan.length + ' 份'),
        ...plan.map(d => el('div', 'field', el('strong', '', d.name), el('p', '', d.change))))
      if (files.length) form.append(el('h3', '', '已写入 ' + files.length + ' 个文件'), ...sync.files(files))
      if (reasons.length) form.append(fold(kind + '依据 · ' + reasons.length, checks(reasons)))
      form.append(el('h3', '', '处理记录'),
        el('ol', 'upgrade-log', log.map(entry => el('li', '', el('strong', '', entry.who),
          el('small', '', new Date(entry.at).toLocaleString('zh-CN')), el('p', '', entry.text)))))
      const stop = () => {
        delete form.dataset.upgradeReport
        form.replaceChildren(el('h2', '', '结束这次' + kind + '？'), el('strong', '', name + ' · ' + job.branch),
          hint('插件将停止跟进，不再派工或写入。已开的会话仍保留，可在 Orca 中查看。'), error,
          el('div', 'tools finish', button('返回进度', 'secondary', () => report(id, jobId)),
            button('确认结束', 'primary', () => submit('upgrade-stop'))))
      }
      form.append(el('div', 'tools finish', !job.closed && button('结束委托', 'link', stop),
        !job.closed && job.state !== 'decision' && button('刷新进度', 'secondary', () => report(id, jobId)),
        button('完成', 'primary', close)))
      show(form)
    } finally { if (!previous) busy(false) }
  }
  const valid = value => /^\d+\.\d+\.\d+$/.test(value)
  const current = p => p.key === state.project?.key
  function status(p) {
    const { version, held, receipts } = state.engine || {}
    const pending = receipts?.[p.key]
    if (activeJob(p)) return { label: task(p).status, pending }
    if (p.unavailable) return { label: '需核对', note: p.unavailable, tone: 'warn' }
    if (p.managed) return { label: '共享引擎', note: p.runtime?.error || p.runtime?.reason || '随插件更新，无需写入仓库。' }
    if (!valid(p.version)) return { label: '需核对', note: '请检查 workflow/engine/VERSION。', tone: 'warn' }
    const diff = valid(version) && p.version.localeCompare(version, 'en', { numeric: true })
    if (diff < 0 && !held) return { label: '可升级', due: true, pending }
    if (diff === 0 && !held) return { label: '已与插件一致', audit: true, pending }
    if (pending) return { label: '待提交', pending, tone: 'good' }
    if (diff > 0) return { label: '版本更高', note: '保留当前版本。' }
    if (diff === 0) return { label: '已是最新版', tone: 'good' }
    return { label: '暂不可用' }
  }

  function entry(back, label = '返回项目设置') {
    const count = library.bindings().filter(p => status(p).due).length
    const active = records().filter(j => !j.closed)
    const waiting = active.filter(j => !j.running).length
    const note = waiting ? waiting + ' 个项目需核对' : active.length ? active.length + ' 个项目处理中' :
      count ? count + ' 个项目可升级' : '所有已绑定项目'
    return button('引擎更新', 'setting-row manage-projects link', () => open(back, label),
      el('span', 'fill', '引擎更新'), el('small', waiting ? 'warn' : count || active.length ? 'blue' : '', note))
  }

  function open(back, label) {
    state.page = 'upgrades'
    footer.replaceChildren()
    tell('')
    const page = el('div', 'settings-page upgrades')
    const active = () => state.page === 'upgrades' && page.isConnected
    drawPage = () => { if (active()) draw() }
    const exit = glyph(label, 'back', back)
    const check = button('重新检查', 'link', load, icon('refresh'), '重新检查')
    top.replaceChildren(el('div', 'bar', exit, el('h1', 'fill', '引擎更新'), check))
    list.replaceChildren(page)
    list.scrollTop = 0

    async function load() {
      busy(true)
      page.replaceChildren(hint('正在检查已绑定的开发分支…'))
      try {
        await library.read(true)
        if (active()) draw()
      } catch (error) {
        if (active()) page.replaceChildren(el('p', 'warn', error.message))
      } finally { busy(false) }
    }

    function draw(message) {
      const { version, held } = state.engine || {}
      const projects = library.bindings()
      const count = projects.filter(p => status(p).due).length
      const banner = el('div', 'form upgrade-intro',
        el('div', 'flex', el('h2', 'fill', '插件内置引擎'), el('strong', '', version ? 'Hive ' + version : '未识别')),
        hint('升级后自动检查文档适配。也可用「检查适配」单独核对当前版本。'),
        held && projects.some(p => !p.managed) && el('p', 'warn', held),
        library.truncated && el('p', 'warn', 'Orca 只返回了部分工作区。'),
        ...state.issues.map(issue => el('p', 'warn', issue)))
      const rows = el('section', 'form', el('div', 'flex',
        el('h2', 'fill', '已绑定项目 · ' + projects.length), count > 0 && el('small', 'blue', count + ' 个可升级')),
        projects.length ? el('div', 'setting-list', projects.map(row)) : hint('在「管理项目」中添加项目后可检查更新。'))
      const notice = el('p', 'good', message)
      notice.setAttribute('role', 'status')
      page.replaceChildren(banner, ...(message ? [notice] : []), rows)
    }

    function resultOf(inspection, version, due) {
      const passed = ['clear', 'reviewed'].includes(inspection.state)
      const result = el('div', 'field',
        inspection.state === 'assigned' ? hint('升级后已自动检查，适配委托已结束。') :
          el('p', passed ? 'good' : 'warn', inspection.text),
        inspection.note && el('small', '', '检查时的知识库 · ' + inspection.note))
      if (!due) return result
      // Keep the last receipt separate from the new release. Unfinished work stays visible.
      const history = el('details', 'upgrade-history', el('summary', '', '上次升级检查 · Hive ' + version), result)
      history.open = !passed
      return history
    }

    function row(p) {
      const { due, audit, label, tone, pending, note } = status(p)
      const version = p.version && 'Hive ' + p.version + (due ? ' → ' + state.engine.version : audit ? ' · ' + label : '')
      const details = () => preview(p, 'upgrade-details')
      const job = task(p), tracking = activeJob(p)
      const inspection = state.engine?.inspections?.[p.key]
      const finished = job?.state === 'done' && job.version === p.version
      const view = () => report(p.id, job.id)
      const inspect = () => preview(p, 'adapt-preview')
      const action = tracking ? button(job.state === 'decision' ? '回复助理' : '查看进度', 'secondary', view) :
        due ? el('div', 'upgrade-actions', button('检查适配', 'secondary', inspect), button('升级', 'primary', () => preview(p))) :
        audit ? button('检查适配', 'primary', inspect) :
        pending ? button('查看改动', 'secondary', details) : el('small', tone, label)
      const item = el('section', 'upgrade-row',
        el('div', 'flex', icon('repo'), el('strong', 'fill', p.name), current(p) && el('small', 'blue', '当前项目')),
        el('div', 'flex', el('div', 'fill', el('div', 'upgrade-branch', p.branch || '未识别分支'),
          version && el('div', 'upgrade-version', version)), action),
        el('small', 'upgrade-path', p.path),
        note && hint(note),
        tracking && el('p', job.running ? 'blue' : 'warn', (job.automatic ? '升级后适配 · ' : '') + job.status +
          (job.handler && !job.status.includes(job.handler) ? ' · ' + job.handler : '')),
        inspection && !tracking && !(finished && job.audit) && resultOf(inspection, p.version, due),
        finished && el('div', 'flex', button('查看报告', 'link', view),
          el('small', '', job.audit ? job.count ? '文档适配 · ' + job.count + ' 份改动' : '已核对，文档无需改动' :
            'Hive ' + job.version + ' · ' + job.count + ' 个文件')),
        pending && el('div', 'flex', el('span', 'good fill', pending + ' 项改动待提交'),
          (due || audit || tracking) && button('查看改动', 'link', details)))
      item.setAttribute('aria-label', p.name + ' · ' + p.branch)
      return item
    }

    async function preview(p, op = 'upgrade-preview') {
      const pending = op === 'upgrade-details', audit = op === 'adapt-preview'
      const args = { id: p.id, key: p.key, from: p.version, version: audit ? p.version : state.engine.version }
      busy(true)
      tell((audit ? '正在检查文档适配 · ' : pending ? '正在核对改动 · ' : '正在预览升级 · ') + p.name + ' · ' + p.branch + '…')
      try {
        const plan = await request(op, args)
        if (active()) sheet(p, plan, pending ? null : args)
      } catch (error) {
        if (active()) failure(p, error, audit)
      } finally { busy(false); tell('') }
    }

    function failure(p, error, audit) {
      show(el('div', 'form', el('h2', '', audit ? '请重新检查适配' : '请重新核对升级'),
        el('strong', '', p.name + ' · ' + p.branch), hint(p.path), el('p', 'warn', error.message),
        el('div', 'tools finish', button('关闭', 'secondary', () => dialog.close()),
          button('重新检查', 'primary', () => { dialog.close(); return load() }))))
    }

    function auditSheet(p, { impact, steps }, close, submit) {
      const { baseline, checks: reasons, standards, documents, issues } = impact
      const attention = standards.filter(row => !['已确认', '待确认', '有原型', '未建立'].includes(row.status))
      const other = standards.filter(row => !attention.includes(row))
      const counts = [...new Set(other.map(d => d.status))].map(status => other.filter(d => d.status === status).length + ' 项' + status)
      const required = reasons.filter(c => c.when !== 'notice')
      const notes = reasons.filter(c => c.when === 'notice')
      const range = baseline && baseline !== p.version ? '已提交 ' + baseline + ' → 本地 ' + p.version :
        baseline ? '已提交版本与本地一致' : '本地 Hive ' + p.version + '，无已提交版本可对照'
      const original = row => {
        const doc = documents.find(d => d.name === row.source)
        return el('div', 'field', el('div', 'flex', el('strong', 'fill', row.title),
          el('span', attention.includes(row) ? 'warn' : '', row.status)),
          row.source && el('small', '', row.source + (doc?.local ? ' · 有本地改动，仅供核对' : '')),
          row.issues.length > 0 && hint(row.issues.join(' ')))
      }
      const migration = !baseline || baseline === p.version ? '按当前版本核对在用资料。' :
        impact.templates.length ? '未发现强制迁移步骤。' : '没有强制迁移步骤，未发现模板文件改动。'
      show(el('div', 'form sync-sheet upgrade-sheet audit-sheet',
        el('div', 'bar', el('h2', 'fill', '文档适配检查'), glyph('关闭', 'close', close)),
        el('div', 'field', el('strong', '', p.name + ' · ' + p.branch), el('small', '', p.path),
          hint('只读检查已完成，未调用模型或改动文件。')),
        el('div', 'upgrade-check', el('strong', '', '版本要求 · Hive ' + p.version), hint(range),
          required.length ? checks(required) : el('p', 'good', migration),
          notes.length > 0 && fold('版本提示 · ' + notes.length, checks(notes))),
        steps.length > 0 && el('h3', '', '项目侧迁移说明'), sync.steps(steps),
        el('div', 'upgrade-check', el('strong', '', '知识库现状 · ' + standards.length + ' 项'),
          hint('资料状态来自知识库，是否需要适配还要核对原文。'),
          issues.map(text => el('p', 'warn', text)),
          attention.map(original), other.length > 0 && el('details', '', el('summary', '', counts.join(' · ')), other.map(original))),
        documents.length > 0 && fold('文档处理范围 · ' + documents.length, documents.map(d => action[d.action] + ' · ' + d.name)),
        impact.hold ? el('p', 'warn', impact.hold) :
          !impact.needs && hint('未找到需要核对的在用文档。可在「知识库」关联原件。'),
        el('div', 'tools finish',
          impact.needs && hint('交办会使用模型。助理兼任文档管理员，TPR 审核方案和改动后才写入本地文档。不重装引擎、不提交或推送。'),
          button('完成', 'secondary', close), impact.needs && submit)))
      dialog.scrollTop = 0
    }

    function sheet(p, plan, args) {
      const close = () => dialog.close()
      const impact = args && plan.impact
      const delegate = !!impact?.needs && (plan.audit || plan.before)
      const optional = !!impact?.needs && !delegate
      const auto = optional && impact.documents.some(d => d.action === 'edit') && el('input')
      if (auto) {
        auto.type = 'checkbox'
        auto.checked = true
      }
      const apply = async () => {
        if (!active()) return
        busy(true)
        submit.textContent = delegate ? '正在交办…' : '正在升级并检查…'
        try {
          const { project, files, job, inspection } = await request(plan.audit ? 'adapt-apply' : 'upgrade-apply',
            { ...args, stamp: plan.stamp, delegate: !!delegate, autoAdapt: !!auto?.checked, confirm: true })
          let message = ''
          if (project) {
            library.remember(project)
            if (current(p)) upgraded(project)
            state.engine.receipts[project.key] = files.length
            if (inspection) (state.engine.inspections ||= {})[project.key] = inspection
            message = project.name + ' · ' + project.branch + ' 已使用 Hive ' + project.version + '。'
          }
          close()
          if (job) {
            track(p.id, job)
            if (!project && current(p) && state.board) await progress()
            if (active()) draw(message + (job.running ? '已交给助理。可在这里或「助理在办」查看进度。' : ''))
            if (!job.running) await report(p.id, job.id)
            return
          }
          if (active()) draw(message + '请检查本地改动后提交。')
        } catch (error) {
          if (active()) failure(p, error, plan.audit)
        } finally { busy(false) }
      }
      const label = () => plan.audit ? '交给助理适配' : delegate ? '交给助理升级' : auto?.checked ? '升级并按需交办' : '确认升级'
      const submit = args && button(label(), 'primary', apply)
      if (auto) auto.onchange = () => {
        submit.textContent = label()
        submit.setAttribute('aria-label', label())
      }
      if (plan.audit) return auditSheet(p, plan, close, submit)
      const tasks = args && current(p) && jobs()
      show(el('div', 'form sync-sheet upgrade-sheet',
        el('div', 'bar', el('h2', 'fill', args ? '升级预览' : plan.adapted ? '本地待提交改动' : '本地升级改动'), glyph('关闭', 'close', close)),
        el('div', 'field', el('strong', '', p.name + ' · ' + p.branch), el('small', '', p.path)),
        el('strong', '', 'Hive ' + p.version + (args ? ' → ' + plan.version : '')),
        hint(delegate ? '有升级前必查事项。助理先用项目模型处理，TPR 分别审核方案和改动，两次通过后再写入。升级后自动复查，不重复交办。不提交或推送。' :
          args ? '引擎在本地开发分支生效后，自动检查文档适配。不提交或推送。' :
          plan.adapted ? '清单包含经审核的文档改动。请在对应分支核对后自行提交。' :
          plan.manual ? '以下改动与已发行的引擎文件一致。请在对应分支核对后自行提交。' :
          '这些改动尚未提交。请在对应分支核对后自行提交。'),
        tasks > 0 && el('p', 'warn', '「助理在办」还有 ' + tasks + ' 件工作。请先核对是否有会话在使用旧引擎。'),
        args && !impact.needs && hint('预计无需适配，检查不调用模型。'),
        optional && !auto && hint('受影响的资料仅供核对，检查后不自动交办。'),
        auto && el('div', 'upgrade-check', el('label', 'flex upgrade-auto', auto, '需要适配时自动交给助理'),
          hint('仅本次有效。交办会使用项目模型。TPR 审核方案和候选改动后才写入文档。取消勾选仍会自动检查。')),
        (delegate || auto) && el('strong', '', '可能参与 · ' + impact.people.map(id => title[id]).join('、')),
        (delegate || auto) && hint('保留历史、已确认原件和本地修改。遇到业务决定会暂停等你回复。'),
        impact?.checks?.length > 0 && checks(impact.checks),
        impact?.needs && fold('在用资料与缺项 · ' + impact.documents.length, impact.documents.map(d => action[d.action] + ' · ' + d.name)),
        impact?.needs && impact.warnings.map(text => el('p', 'warn', text)),
        plan.steps.length > 0 && el('h3', '', '项目侧迁移说明'), sync.steps(plan.steps),
        el('h3', '', (delegate ? '安装文件 · ' : args ? '将改动 ' : '待提交 ') + plan.files.length + ' 个文件'), sync.files(plan.files),
        el('div', 'tools finish', button(args ? '取消' : '完成', 'secondary', close), submit)))
    }
    return load()
  }
  return { entry, report, watch }
}
