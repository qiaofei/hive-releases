// Save one setting at a time. Keep drafts alive when another setting is saved.
window.hiveExtras = ({ el, button, select, teamForm }) => {
  let pane, previous
  const vendors = { claude: 'Claude', codex: 'Codex', gemini: 'Antigravity' }
  const sequence = value => value.length ? value.map(id => vendors[id]).join(' → ') : '等待额度恢复'
  const choices = Object.keys(vendors)
  const sequences = (list = []) => [list, ...choices.filter(id => !list.includes(id)).flatMap(id => sequences([...list, id]))]
  const fallback = sequences().map(items => [items.join(','), sequence(items)])
  const status = text => {
    const note = el('p', 'hint', text)
    note.setAttribute('role', 'status')
    return note
  }

  function display(row, value, helpers) {
    if (value == null) {
      if (row.kind === 'fallback') return '自动选择'
      if (row.kind === 'model') return '工具默认'
      return '未设置'
    }
    switch (row.kind) {
      case 'model': return helpers.say(row, value)
      case 'vendor': return vendors[value] || row.empty
      case 'fallback': return sequence(value)
      case 'bool': return value ? '开' : '关'
      case 'time': return value || '已关闭'
      case 'number': return value + (row.unit ? ' ' + row.unit : '')
      case 'seats': return value.split(',').map(s => vendors[s.trim()] || s).join('、')
      default: return Array.isArray(value) ? (value.length ? value.join('、') : row.empty || '无') : value
    }
  }

  function field(row, helpers) {
    const { kind, label, now, vendor } = row
    if (kind === 'model') {
      const value = helpers.split(vendor, now)
      const node = helpers.modelFields(vendor, value, row.id.replace(/[^a-z0-9]/gi, '-'), row.lock)
      return { node, read() {
        if (!value.base || !value.effort) throw new Error('请选好模型和强度。')
        return helpers.join(vendor, value.base, value.effort)
      } }
    }
    if (kind === 'multi') {
      const inputs = []
      const node = el('div', 'extra-options', row.choices.map(choice => {
        const input = el('input')
        Object.assign(input, { type: 'checkbox', checked: now?.includes(choice) || false, value: choice })
        inputs.push(input)
        return el('label', 'flex', input, choice)
      }))
      node.setAttribute('role', 'group')
      node.setAttribute('aria-label', label)
      return { node, read: () => inputs.filter(b => b.checked).map(b => b.value) }
    }
    if (kind === 'seats') {
      const presets = [
        ['claude,codex', 'Claude、Codex'], ['claude,gemini', 'Claude、Antigravity'],
        ['codex,gemini', 'Codex、Antigravity'], ['claude,codex,gemini', '三家各一席'],
        ...choices.map(id => [id, vendors[id] + ' 两席'])
      ]
      const input = el('input', 'extra-input')
      input.setAttribute('aria-label', '自定义席位')
      input.placeholder = 'claude:求稳,claude:求简'
      const custom = !!now && !presets.some(([value]) => value === now)
      if (custom) input.value = now
      input.hidden = !custom
      const options = [['', row.preset ? '跟随预设' : '每次讨论时选择'], ...presets, ['custom', '自定义席位…']]
      const field = select(label, options, custom ? 'custom' : now || '', id => {
        input.hidden = id !== 'custom'
        if (!input.hidden) input.focus()
      })
      return { node: el('div', 'form', el('label', 'flex pref-field', el('span', 'fill', label), field), input),
        read() {
          if (field.value !== 'custom') return field.value || null
          if (!input.value.trim()) throw new Error('请填写自定义席位。')
          return input.value.trim().replaceAll('，', ',').replaceAll('：', ':')
        } }
    }
    if (kind === 'vendor' || kind === 'bool' || kind === 'fallback') {
      const options = kind === 'vendor' ? [['', row.empty], ...Object.entries(vendors)]
        : kind === 'bool' ? [['true', '开'], ['false', '关']] : [['auto', row.preset == null ? '自动选择' : '跟随预设'], ...fallback]
      const selected = kind === 'fallback' ? (now?.join(',') ?? 'auto') : String(now ?? '')
      const input = select(label, options, selected)
      return { node: el('label', 'flex pref-field', el('span', 'fill', label), input), read() {
        if (kind === 'fallback') return input.value === 'auto' ? null : input.value ? input.value.split(',') : []
        return kind === 'bool' ? input.value === 'true' : input.value
      } }
    }
    const multiple = kind === 'list' || kind === 'branches'
    const input = el(multiple ? 'textarea' : 'input', 'extra-input')
    input.setAttribute('aria-label', label)
    if (kind === 'number') Object.assign(input, { type: 'number', min: row.min, max: row.max ?? 2147483647, step: row.decimal ? 'any' : 1, required: true })
    if (kind === 'time') input.type = 'time'
    input.value = multiple ? (now || []).join('\n') : now ?? ''
    const node = kind === 'number' ? el('label', 'flex', el('span', 'fill', label), input, row.unit) : input
    return { node, read() {
      if (!input.reportValidity()) throw new Error('请检查填写内容。')
      if (multiple) return input.value.split('\n').map(v => v.trim()).filter(Boolean)
      if (kind === 'number') return input.valueAsNumber
      return input.value.trim()
    } }
  }

  function setting(row, team, save, helpers) {
    if (row.readonly) return el('div', 'setting-row', el('span', 'fill', row.label), el('small', 'pref-value', row.readonly))
    const box = el('div', 'setting-row pref')
    const title = el('span', 'fill', row.label, row.mine && el('small', 'blue', ' · 本机'))
    const toggle = button(row.label, 'pref-toggle', () => editor ? close() : open(),
      title, el('span', 'pref-value cut', display(row, row.now, helpers)))
    toggle.name = 'pref-' + row.id
    toggle.title = row.id.slice(6) + ' · ' + display(row, row.now, helpers)
    toggle.setAttribute('aria-expanded', 'false')
    box.append(toggle)
    let editor
    function close() {
      editor.remove()
      editor = null
      toggle.setAttribute('aria-expanded', 'false')
      toggle.focus()
    }
    function open() {
      const control = field(row, helpers)
      const error = el('p', 'bad')
      error.setAttribute('role', 'alert')
      async function apply(reset = false) {
        try {
          const value = reset ? null : control.read()
          await save([{ id: row.id, value }], team)
          if (box.isConnected) close()
        } catch (e) { error.textContent = e.message }
      }
      const notice = team ? '保存会修改当前分支的 workflow/config.toml，需要提交后与团队共享。'
        : row.mine ? '恢复后将使用' + display(row, row.preset, helpers) + '。' : ''
      const actions = el('div', 'tools finish', row.mine && button('恢复预设', 'link', () => apply(true)),
        button('取消', 'secondary', close), button(team ? '保存到项目' : '保存到本机', 'primary', () => apply()))
      editor = el('div', 'form pref-edit', control.node, row.hint && el('p', 'hint', row.hint),
        notice && el('p', 'hint', notice), error, actions)
      box.append(editor)
      toggle.setAttribute('aria-expanded', 'true')
      editor.querySelector('input,textarea,select')?.focus({ preventScroll: true })
    }
    return box
  }

  return (config, save, helpers) => {
    if (!config.extras?.length) {
      const empty = status('当前项目没有可配置的测试与协作工具。')
      empty.setAttribute('data-pane', 'tools')
      return empty
    }
    if (!pane?.isConnected || previous.file !== config.file) {
      pane = el('div', 'extra-pane')
      pane.dataset.pane = 'tools'
      previous = { file: config.file, groups: new Map() }
    }
    const groups = config.extras
    if (JSON.stringify(groups) === previous.snapshot) return pane
    const sections = []
    for (const team of [false, true]) {
      const list = el('div', 'setting-list')
      for (const group of groups.filter(g => g.team === team)) {
        const cached = previous.groups.get(group.label)
        const signature = JSON.stringify(group)
        if (cached?.signature === signature) {
          list.append(cached.node)
          continue
        }
        const count = group.rows.filter(r => r.mine).length
        const note = group.rows.every(r => r.readonly) ? '只读' : count ? count + ' 项已自定' : ''
        const node = helpers.fold('extras-' + group.label, group.label, note)
        if (cached) node.open = cached.node.open
        const rows = new Map()
        for (const row of group.rows) {
          const key = JSON.stringify(row)
          const field = cached?.rows.get(key) || setting(row, team, save, helpers)
          node.append(field)
          rows.set(key, field)
        }
        if (group.hint) node.append(el('p', 'hint', group.hint))
        previous.groups.set(group.label, { signature, node, rows })
        list.append(node)
      }
      if (list.children.length) sections.push(el('section', 'form',
        el('h2', '', team ? '项目规则' : '工具偏好', el('small', '', team ? '当前分支' : '本机')), list,
        team ? button('通过 Hive 会话更改接入配置', 'link pref-team', teamForm)
          : status('各开发分支共用本机设置。仅列出当前项目支持的选项。')))
    }
    previous.snapshot = JSON.stringify(groups)
    pane.replaceChildren(...sections)
    return pane
  }
}
