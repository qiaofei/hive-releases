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
    entry.querySelector(':scope > .role-description')?.remove()
    entry.querySelector(':scope > .role-tools')?.remove()
    const profile = role.workProfile
    if (profile) {
      if (role.job && entry.matches('.pref')) entry.querySelector('.role-skills').before(el('p', 'role-description', role.job))
      const mode = profile.mode === 'special' ?
        '仅从受控的专用入口执行。' : profile.mode === 'team' ? '由所属团队分派，跟随团队交件。' :
          '负责交件时可以在 Work 里编排这些内置工具。'
      entry.append(el('div', 'role-tools', el('strong', '', '工具'), el('p', 'hint', mode),
        profile.tools.length > 0 && el('div', 'tools', profile.tools.map(tool => el('small', '', tool)))))
    }
    return entry
  }
  const teams = (cards.teams || []).slice()
  // Keep the project's ordering within each group. The shared assistant is the first stop in works.
  const assistant = teams.find(team => team.roles.some(role => role.cards.includes('assistant')))
  if (assistant) teams.unshift(...teams.splice(teams.indexOf(assistant), 1))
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
  const search = Object.assign(el('input', 'team-query'), { type: 'search', placeholder: '搜索岗位、职责或卡名', value: selection.query || '' })
  search.setAttribute('aria-label', search.placeholder)
  const empty = el('p', 'muted', '没找到匹配的岗位。试试中文名、职责或岗位卡名。')
  empty.setAttribute('role', 'status')
  function filter() {
    selection.query = search.value
    const query = search.value.trim().toLowerCase()
    let found = 0
    for (const [key, { tab, pane, entries, countLabel, availability }] of panes) {
      const active = key === selection.team && !query
      tab.setAttribute('aria-pressed', String(active))
      for (const { node, text } of entries) node.hidden = !!query && !text.includes(query)
      const count = entries.filter(e => !e.node.hidden).length
      pane.hidden = query ? !count : !active
      countLabel.textContent = query ? '匹配 ' + count + ' 个岗位' : availability
      if (!pane.hidden) found++
    }
    empty.hidden = !!found
  }
  function activate(id) {
    selection.team = id
    search.value = ''
    filter()
  }
  search.oninput = filter

  let total = 0
  for (const team of teams) {
    const category = team.label.replace(/团队$/, '')
    const primary = team.roles
    const count = primary.length + ' 个岗位'
    total += primary.length
    const edits = role => role.cards.some(key => groups.get(key)?.some(item => !item.readonly))
    const editable = primary.filter(edits).length
    const having = test => team.roles.filter(role => role.cards.some(key => groups.get(key)?.some(test))).length
    const changed = having(moved)
    const mine = having(item => item.mine != null)
    const mark = changed ? '预设有更新' : mine > 0 && mine + ' 个已改'
    const tab = button([category, count, mark].filter(Boolean).join('，'), 'team-choice', () => activate(team.id),
      el('strong', '', category), el('small', '', primary.length, el('span', 'team-unit', ' 个岗位')),
      mark && el('small', 'team-mark ' + (changed ? 'warn' : 'blue'), mark))
    if (mark) tab.title = mark
    tab.name = 'team-' + team.id
    picker.append(tab)
    const entries = primary.map(role => ({
      node: withSkills(roleInfo(role, team), role),
      text: [category, team.label, role.id, role.title, role.label, role.job, ...role.cards.map(key => key + '.md')].join(' ').toLowerCase()
    }))
    const roster = el('div', 'setting-list', entries.map(r => r.node))
    const availability = editable ? editable + ' 个岗位可设置模型' : '沿用模型'
    const countLabel = el('small', '', availability)
    const pane = el('div', 'form team-roster', el('h2', '', category, countLabel), roster)
    panes.set(team.id, { tab, pane, entries, changed, countLabel, availability })
  }
  if (!panes.has(selection.team)) selection.team = cards.teams.find(team => panes.get(team.id).changed)?.id || teams[0].id
  filter()
  const overview = el('div', 'form', el('h2', '', '项目岗位库', el('small', '', total + ' 个岗位')),
    el('p', 'hint', assistant ? '项目助理负责跟进。各岗位按步骤接手，换岗位不会扩大权限。' : '点岗位查看职责、模型、Skills 和工具。'),
    search, picker, empty)
  return [overview, ...Array.from(panes.values(), entry => entry.pane)]
}
