// Local readiness and the version actually used by this checkout, independent of board availability.
window.hiveEnvironment = ({ state, el, button, request, busy, tell, show, dialog, choose, settings, refresh, discover }) => {
  const node = el('aside', 'environment-alert')
  const section = el('section', 'form environment')
  node.setAttribute('aria-live', 'polite')
  section.setAttribute('aria-label', '环境与更新')
  const names = { ok: '通过', blocked: '阻塞', limited: '受限', unknown: '未确认', off: '未启用' }
  const impacts = { local: '本机工作台', knowledge: '知识库', lark: '飞书原单', develop: '自动开发',
    qa: '增量测试', duty: '值守', resume: '续跑' }
  const seen = { marketplace: 'Orca 插件目录', git: 'Git 直装', 'local-path': '本机目录', development: '开发目录' }
  const guide = {
    marketplace: '在 Orca 的插件管理中检查更新。新版通过本机校验后，兼容项目的新任务自动使用。',
    git: 'Git 直装需手动更新。要跟随目录更新，请先保留个人设置，再改从团队插件目录安装。',
    'local-path': '本机目录版需要从新版仓库根目录重新安装。切换到团队插件目录前，请先保留个人设置。',
    development: '开发目录的重载仅用于测试。正式分发请使用团队插件目录。'
  }
  let ticket = 0, reading = false, data, failure, expanded = false
  const action = (name, go) => button(name, 'secondary', go)
  const close = () => dialog.close()
  const hint = words => el('p', 'hint', words)
  const group = (label, paths) => paths?.length > 0 && el('details', 'identity',
    el('summary', '', label + ' · ' + paths.length), el('ul', 'knowledge-files', paths.map(n => el('li', '', n))))
  const pair = (label, text) => el('div', 'setting-row', el('span', 'fill', label), el('strong', '', text || '待核对'))
  function issues() {
    const rows = data?.checks || []
    const ok = id => rows.some(row => row.id === id && row.state === 'ok')
    return rows.filter(row => row.state === 'blocked' || row.state === 'limited' ||
      data.online && row.state === 'unknown' &&
      (row.id === 'lark' || row.id === 'tables' && ok('lark') || row.id === 'github' && ok('origin')))
  }

  function before(scope) {
    const rows = issues().filter(row => row.affects.includes(scope))
    if (rows.length) return el('div', 'form', el('strong', 'warn', impacts[scope] + '前需核对'),
      rows.map(row => hint(row.title + ' · ' + row.reason + row.next)),
      hint('可先讨论需求。请在项目设置的「环境与更新」里核对后再执行。'))
  }

  function reset() {
    ++ticket
    data = failure = undefined
    reading = expanded = false
    node.replaceChildren()
    section.replaceChildren()
  }

  async function load(retry = false) {
    const key = state.project?.key
    if (!key) return
    const turn = ++ticket
    const current = () => turn === ticket && key === state.project?.key
    reading = true
    draw()
    try {
      const reply = await request('environment', { retry })
      if (!current()) return
      data = reply
      failure = reply.issues?.join(' ') || reply.info?.error || reply.info?.warning || ''
    } catch (error) {
      if (!current()) return
      failure = error.message
      data = undefined
    } finally {
      if (current()) {
        reading = false
        draw()
      }
    }
  }

  function open() {
    expanded = true
    draw()
    return settings('general')
  }

  function confirmChange(title, reason, op, args, approval) {
    const check = el('input')
    check.type = 'checkbox'
    const error = el('p', 'bad')
    const submit = button('确认' + title, 'primary', async () => {
      if (approval && !check.checked) return
      busy(true)
      let result
      try {
        result = await request(op, { ...args, confirm: true })
      } catch (why) {
        error.textContent = why.message
        submit.remove()
        return
      } finally { busy(false) }
      close()
      await choose(result.project, false)
      tell(result.changed ? '已写入迁移分支。请核对改动并按项目流程提交。' :
        '新任务使用 ' + result.project.version + '。已开工的任务保留原版。', 'good')
    })
    if (approval) {
      submit.disabled = true
      check.onchange = () => { submit.disabled = !check.checked }
    }
    show(el('div', 'form', el('h2', '', title), ...reason,
      approval && el('label', 'knowledge-check', check, approval), error,
      el('div', 'tools finish', action('取消', close), submit)))
  }

  function change(info, follow) {
    const title = follow ? '恢复跟随新版' : '回退至 ' + info.previous
    confirmChange(title, [el('p', '', state.project.name + ' · 当前 ' + info.engine),
      hint('仅影响这台电脑、同一仓库各分支接下来的新任务。未结束的任务和班次继续使用开工版本。项目文件和其他项目不变。')],
    'runtime-change', { action: follow ? 'follow' : 'rollback' })
  }

  async function migrate() {
    const key = state.project.key
    busy(true)
    let preview
    try { preview = await request('migration-preview') }
    finally { busy(false) }
    if (state.project?.key !== key) return
    const reasons = [
      el('p', '', state.project.name + ' · ' + preview.branch + ' · ' + preview.version + ' → ' + preview.target),
      hint('在当前分支写入稳定入口，移除已核实的标准副本。个人配置、项目资料和自定义文件保留。不会提交、切换分支或写入飞书。'),
      ...preview.blockers.map(text => el('p', 'warn', text)),
      group('新增或替换入口', preview.write), group('移除标准副本', preview.remove),
      group('保留自定义或仍被引用的文件', preview.kept), group('需要核对的外部引用', preview.references),
      hint('自定义卡片不会自动覆盖共享岗位。请先核对引用，并确认其他成员已收尾或保留旧检出。')
    ]
    if (preview.blockers.length) {
      return show(el('div', 'form', el('h2', '', '迁移预览'), ...reasons,
        el('div', 'tools finish', action('关闭', close))))
    }
    confirmChange('迁移到共享引擎', reasons, 'migration-apply', { stamp: preview.stamp },
      '已核对自定义内容、引用和其他电脑的在途任务')
  }

  function versions(info) {
    const p = state.project
    const kind = info?.install?.kind
    const shared = p.managed
    const bindings = info?.bindings || []
    const actions = el('div', 'tools')
    if (shared && info?.previous && !info.pin) actions.append(action('本机回退', () => change(info, false)))
    if (shared && info?.paused) actions.append(action('恢复跟随', () => change(info, true)))
    if (!shared && state.board && p.repo.startsWith('git:')) actions.append(action('预览迁移', migrate))
    return el('div', 'form env-versions',
      el('div', 'setting-list',
        pair('Hive 发行版', state.pluginVersion), pair('安装来源', seen[kind] || '待核对'),
        shared && info?.channel && pair('本机渠道', { stable: '正式', trial: '试用', local: '本地' }[info.channel]),
        pair('插件内置引擎', info?.bundled),
        shared && info?.latest && info.latest !== info.bundled && pair('本机已准备', info.latest),
        pair(shared ? '新任务使用' : '仓内引擎', shared ? info?.engine : p.version)),
      hint(guide[kind] || '请在 Orca 插件管理中核对安装来源和可用更新。'),
      kind === 'git' && info.install.pluginKey && hint('手动更新命令：orca plugin update ' + info.install.pluginKey),
      shared ? hint(info?.reason || (info?.engine ? '共享模式按项目选择兼容版，无需同步到 main。' :
        '请核对本机引擎和项目入口。原有进度保留，避免重复交办。')) :
        hint('当前分支使用仓内引擎。负责人可预览一次性迁移。'),
      bindings.length > 0 && el('details', 'identity', el('summary', '', '任务与班次 · ' + bindings.length),
        el('div', 'setting-list', bindings.map(row => pair(row.name, (row.engine || '旧版') +
          (row.available ? ' · 已绑定' : ' · 需核实'))))),
      actions, window.hiveTransfer?.({ el, button, request, show, dialog, busy, tell, discover }))
  }

  function finding(row) {
    return el('div', 'env-check ' + row.state,
      el('div', 'bar', el('strong', 'fill', row.title), el('span', 'env-badge', names[row.state])),
      el('p', '', row.reason),
      row.next && hint(row.owner + ' · ' + row.next),
      row.state !== 'ok' && row.state !== 'off' && row.affects?.length > 0 &&
        el('small', 'muted', '涉及' + row.affects.map(id => impacts[id]).filter(Boolean).join('、')))
  }

  function draw() {
    const p = state.project
    if (!p) return
    const rows = data?.checks || []
    const problems = issues()
    // Unconfigured optional services and normal in-flight work are quiet.
    const relevant = problems.find(row => row.id.startsWith('binding-') ||
      row.affects.some(scope => ['local', 'lark', 'knowledge'].includes(scope)))
    // The desk already says so, with a button to read it again.
    const message = state.stale ? '' : failure || (data?.reload ? '运行包已就绪，请刷新项目。' : relevant?.reason)
    node.replaceChildren()
    if (message) node.append(el('span', 'fill', message), button('环境与更新', 'link', open))
    const summary = reading ? '正在检测…' : failure ? '需处理' : problems.length ? problems.length + ' 项需处理' :
      data ? (rows.some(r => r.state === 'unknown') ? '有待核实项' : '本机正常') : '查看'
    const controls = el('div', 'tools')
    const again = action('重新检测', () => load(true))
    again.disabled = reading
    controls.append(again)
    if (data?.reload || failure) controls.append(action('刷新项目', discover))
    else if (state.board && rows.some(r => r.id === 'tables')) controls.append(action('刷新原单', refresh))
    const extra = rows.filter(r => !problems.includes(r))
    const scope = el('details', 'identity env-detail',
      el('summary', '', '其他检查 · ' + extra.length), el('div', 'setting-list', extra.map(finding)))
    const title = button('环境与更新', 'setting-row env-toggle', () => {
      expanded = !expanded
      draw()
      if (expanded && !data && !reading) load()
    }, el('strong', 'fill', '环境与更新'), el('span', problems.length || failure ? 'warn' : 'muted', summary),
    el('span', 'muted', expanded ? '−' : '+'))
    title.setAttribute('aria-expanded', String(expanded))
    section.replaceChildren(title)
    if (!expanded) return
    const time = data?.checkedAt && new Date(data.checkedAt).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    section.append(el('div', 'form env-detail', controls,
      hint((time ? time + ' 已检查。' : '') + '重新检测会按项目配置查询飞书账号、表结构和 GitHub 分支。仅限读取，不运行项目脚本或调用模型。'),
      failure && el('p', 'warn', failure), data?.reload && el('p', 'warn', '运行包已就绪，请刷新项目。'),
      problems.length > 0 && el('div', 'setting-list', problems.map(finding)),
      extra.length > 0 && scope, versions(data?.info)))
  }

  return { reset, load, node, section, open, before }
}


window.hiveTransfer = ({ el, button, request, show, dialog, busy, tell, discover }) => {
  const open = async restore => {
    let preview
    if (restore) {
      busy(true)
      try { preview = await request('preferences-preview') }
      finally { busy(false) }
    }
    const title = restore ? '导入本机设置' : '保留个人设置'
    const error = el('p', 'bad')
    error.setAttribute('role', 'alert')
    const confirm = button('确认' + (restore ? '导入' : '保存'), 'primary', async () => {
      busy(true)
      let result
      try {
        result = await request(restore ? 'preferences-import' : 'preferences-export',
          { confirm: true, ...(restore && { stamp: preview.stamp }) })
      } catch (reason) {
        error.textContent = reason.message
        return
      } finally { busy(false) }
      dialog.close()
      if (restore) await discover()
      tell((restore ? '已导入 ' : '本机已保留 ') + result.count + ' 个项目和可用的会话偏好。', 'good')
    })
    if (restore && !preview.projects.length && !preview.preference) confirm.disabled = true
    show(el('div', 'form', el('h2', '', title),
      el('p', '', restore ? '以下工作区与备份一致。现有项目和偏好保持原样。' :
        '在这台电脑保存项目清单、上次使用的工作区和会话偏好，替换上一次备份。换安装来源前先保存，重新安装后再导入。'),
      restore && preview.projects.map(p => el('div', 'field', p.name + ' · ' + p.branch, el('small', '', p.path))),
      restore && preview.preference && el('p', 'hint', '一并恢复会话偏好。'),
      restore && preview.skipped > 0 && el('p', 'hint', preview.skipped + ' 个项目已存在、已变更或未在 Orca 中打开。'),
      el('p', 'hint', '仅本机使用。不会转移登录信息、值守授权、同步记录或未确认的操作。'),
      error, el('div', 'tools finish', button('取消', 'secondary', () => dialog.close()), confirm)))
  }
  return el('details', 'identity env-transfer', el('summary', '', '更换安装来源时迁移设置'),
    el('div', 'tools', button('保留个人设置', 'secondary', () => open(false)),
      button('导入本机设置', 'secondary', () => open(true))))
}
