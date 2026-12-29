// Legacy group IDs are filters only. Only existing model rows create editors.
window.hiveTeams = ({ el, button, fold, cards, groups, model, selection, moved, writer, skills }) => {
  const manual = new Map((cards.manual || []).map(card => [card.key, card.label]))
  const label = role => el('span', 'pref-label', role.title,
    role.label && role.title !== role.label && el('small', '', role.label))
  const cardName = (key, role) => {
    const use = key === 'pm' && role.cards.includes('manager') ? '方案与交付' : manual.get(key)
    return use && use !== role.label ? use + ' · ' + key + '.md' : key + '.md'
  }
  const roleInfo = (role, team) => {
    const keys = role.cards.filter(key => groups.has(key))
    const isManual = role.cards.every(key => manual.has(key))
    const inherited = team.id === 'dev' && !isManual && writer === 'gemini'
    // One manual session preference can cover multiple entry cards, e.g. pm and manager.
    const covered = new Set(keys.flatMap(key => groups.get(key)[0].cards || [key]))
    const files = role.cards.filter(key => !covered.has(key))
    if (keys.length === 1) {
      const manualKeys = files.filter(key => manual.has(key))
      const note = manualKeys.length ? manualKeys.map(key => cardName(key, role)).join('、') + ' 沿用当前会话。' : ''
      return model(keys[0], { ...role, note })
    }
    const note = keys.length ? '' : isManual ? '沿用会话' : inherited ? '跟随主会话' : '沿用模型'
    const entry = fold('role-' + team.id + '-' + role.id, label(role), '', keys.some(key => groups.get(key).some(moved)))
    entry.classList.add('role-info')
    if (note) entry.querySelector('summary').append(el('small', 'role-use', note))
    if (role.job) entry.append(el('p', 'pref-note', role.job))
    if (keys.length) {
      // A project can attach several independently configured cards to one role.
      for (const key of keys) {
        const use = key === 'planner' ? '自动开发' : manual.get(key)
        entry.append(model(key, use && { title: key, label: use }))
      }
    } else {
      const hint = isManual ? '手动启动时沿用当前会话的模型和强度。'
        : inherited ? 'Antigravity 子任务沿用主会话的模型和强度。'
          : '这个岗位没有单独的模型设置。'
      entry.append(el('p', 'hint pref-note', hint))
    }
    if (files.length) entry.append(el('div', 'role-files', files.map(key => el('small', '', cardName(key, role)))))
    return entry
  }

  // Keep one Skill control per job, even if several cards or models belong to it.
  const withSkills = (entry, role) => {
    entry.append(skills.control(role, entry.querySelector('.pref-label')))
    return entry
  }
  const teams = cards.teams || []
  if (!teams.length) {
    // Older engines expose card identifiers but do not declare reporting lines.
    const result = []
    const list = el('div', 'setting-list')
    for (const [key, entries] of groups) {
      if (['role', 'session'].includes(entries[0].kind)) list.append(withSkills(model(key), { id: key, label: entries[0].label }))
    }
    if (list.children.length) result.push(el('div', 'form',
      el('h2', '', '岗位管理', el('small', '', '本机')), list,
      el('p', 'hint', '当前项目未提供团队目录，按岗位卡配置模型和 Skills。')))
    return result
  }

  const picker = el('div', 'team-picker')
  picker.setAttribute('role', 'group')
  picker.setAttribute('aria-label', '筛选岗位')
  const panes = new Map()
  function activate(id) {
    selection.team = id
    for (const [key, { tab, pane }] of panes) {
      const active = key === id
      tab.setAttribute('aria-pressed', String(active))
      pane.hidden = !active
    }
  }

  let total = 0, firstChanged
  for (const team of teams) {
    const category = team.label === '助理团队' ? '协调与支持' : team.label.replace(/团队$/, '')
    const count = team.roles.length + ' 个岗位'
    total += team.roles.length
    const edits = role => role.cards.some(key => groups.get(key)?.some(item => !item.readonly))
    const editable = team.roles.filter(edits).length
    const having = test => team.roles.filter(role => role.cards.some(key => groups.get(key)?.some(test))).length
    const changed = having(moved)
    const mine = having(item => item.mine != null)
    const mark = changed ? '预设有更新' : mine > 0 && mine + ' 个已改'
    if (changed) firstChanged ||= team.id
    const tab = button([category, count, mark].filter(Boolean).join('，'), 'team-choice', () => activate(team.id),
      el('span', 'flex', el('strong', 'fill', category), el('small', '', count)),
      mark && el('small', changed ? 'warn' : 'blue', mark))
    tab.name = 'team-' + team.id
    picker.append(tab)
    const roster = el('div', 'setting-list', team.roles.map(role => withSkills(roleInfo(role, team), role)))
    const pane = el('div', 'form team-roster', el('h2', '', category,
      el('small', '', editable ? editable + ' 个岗位可设置模型' : '沿用模型')),
      el('p', 'hint', '点岗位查看职责、模型和 Skills。设置仅在本机生效。'), roster)
    panes.set(team.id, { tab, pane })
  }
  activate(panes.has(selection.team) ? selection.team : firstChanged || (panes.has('dev') ? 'dev' : teams[0].id))
  const overview = el('div', 'form', el('h2', '', '项目岗位库', el('small', '', total + ' 个岗位')),
    el('p', 'hint', '分类方便查找。按任务选择岗位，具体操作仍需核对项目权限。'), picker)
  return [overview, ...Array.from(panes.values(), entry => entry.pane)]
}
