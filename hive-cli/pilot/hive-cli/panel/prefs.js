// Team settings are written to the selected checkout. AI and concurrency overrides are personal.
window.hivePrefs = ({ state, el, button, select, request, busy, teamForm, repairForm, changed, renewed, extras, show, dialog }) => {
  const tiers = { strong: '强档', top: '最高档' }
  let models, asked, expanded

  const config = () => state.board?.config
  const moved = item => item.was !== undefined
  const vendor = id => config().vendors.find(v => v.id === id)?.name || id
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)

  /** Antigravity puts the effort into the model's name. Everyone else takes it separately. */
  function split(who, value) {
    if (!value) return { base: '', effort: '' }
    const tail = '-' + value.effort
    return { base: who === 'gemini' && value.model.endsWith(tail) ? value.model.slice(0, -tail.length) : value.model, effort: value.effort }
  }
  const join = (who, base, effort) => ({ model: who === 'gemini' ? base + '-' + effort : base, effort })

  function sessionNames(value) {
    const agent = state.agents?.find(a => a.id === value.agent)
    const model = agent?.models.find(m => m.id === value.model)
    return { tool: agent?.name || value.agent, name: model?.name || value.model }
  }

  // Keep the full workspace model label in the picker and the accessible name.
  function sessionSummary(value) {
    const { tool, name } = sessionNames(value)
    const short = name.replace(/\s*(?:\(latest\)|（latest）|\[latest\]|[·—–-]\s*latest|\s+latest)$/i, '')
    return el('span', 'pref-value fill session-value', el('span', '', short || name),
      el('small', '', tool + ' · ' + (value.effort || '默认强度')))
  }

  function say(item, value) {
    if (item.id === 'parallel') return value + ' 条'
    if (item.id === 'order') return value.map((id, i) => i === 1 && id === value[0] ? '同平台审查' : id && vendor(id)).filter(Boolean).join(' → ')
    if (item.kind === 'session') {
      if (!value) return item.delegated ? '未指定' : '跟随新会话'
      const { tool, name } = sessionNames(value)
      return [tool, name, value.effort].filter(Boolean).join(' · ')
    }
    if (!value) return '未设置'
    const { base, effort } = split(item.vendor, value)
    const name = models[item.vendor]?.find(m => m.id === base)?.name || base
    return effort ? name + ' · ' + effort : name
  }

  async function act(op, args) {
    const board = state.board
    const key = state.project.key
    const focus = document.activeElement?.closest('.pref')?.querySelector('.pref-toggle, select')?.name
    busy(true)
    try {
      const reply = await request(op, args)
      if (board !== state.board || key !== state.project?.key) return
      board.config = reply.config
      if (reply.project) renewed(reply.project)
    } finally { busy(false) }
    changed()
    if (focus) document.getElementsByName(focus)[0]?.focus()
  }
  const listed = (c, id) => [...c.items, ...c.project || [], ...(c.extras || []).flatMap(group => group.rows)].find(item => item.id === id)

  /** Another session can write the same file while this page is open. The save was refused, so nothing is
   * lost: take the new version and send again. Only when it changed the very thing being saved, ask. */
  async function save(changes, team = false) {
    const board = state.board, old = config()
    const send = () => act('configure', { confirm: true, stamp: config().stamp, changes, team })
    try { return await send() } catch (reason) {
      let fresh
      busy(true)
      try { fresh = (await request('config')).config } catch { throw reason } finally { busy(false) }
      if (board !== state.board || fresh.stamp === old.stamp) throw reason
      board.config = fresh
      const theirs = changes.map(({ id }) => listed(fresh, id)).find(item => item && !same(item.now, listed(old, item.id)?.now))
      if (!theirs) return send()
      throw new Error('刚有人把这项改' + (fresh.items.includes(theirs) ? '成了 ' + say(theirs, theirs.now) : '了') + '。要按你选的来，再确认一次。')
    }
  }

  function menu(label, name, options, value, onChange) {
    const field = select(name, options, value, onChange)
    field.setAttribute('aria-label', label)
    return field
  }
  const field = (label, ...args) => el('label', 'flex pref-field', el('span', 'fill', label), menu(label, ...args))

  function fold(id, label, note, changed = false) {
    const details = el('details', 'pref-fold', el('summary', '', label, note && el('small', '', note)))
    const open = expanded
    details.open = changed || open.has(id)
    details.ontoggle = () => details.open ? open.add(id) : open.delete(id)
    return details
  }

  function ask(who, cache = models, pending = asked) {
    pending[who] ||= request('models', { vendor: who }).then(reply => { cache[who] = reply.models }, error => {
      delete pending[who]
      throw error
    })
    return pending[who]
  }

  /** Model and effort of one vendor. `value` is { base, effort } and is kept up to date. */
  function modelFields(who, value, name, locked = '') {
    const box = el('div', 'form')
    const paint = problem => {
      const focus = box.isConnected && box.contains(document.activeElement) && document.activeElement.name
      const known = (models[who] || []).filter(m => !locked ||
        (locked === 'top' ? m.efforts.length : m.efforts.includes(locked)))
      const missing = value.base && !known.some(m => m.id === value.base)
      // Keep an existing model from an older installation selectable. Don't invent
      // effort levels for a model the installed tool no longer advertises.
      const offer = missing
        ? [{ id: value.base, name: value.base, efforts: [value.effort].filter(Boolean) }, ...known] : known
      const efforts = offer.find(m => m.id === value.base)?.efforts || []
      if (locked && value.base) {
        // agy-models sorts the available efforts from lowest to highest.
        value.effort = locked === 'top' ? (missing ? '' : efforts.at(-1)) : locked
      }
      const set = next => {
        Object.assign(value, next)
        const now = offer.find(m => m.id === value.base)?.efforts || []
        if (!now.includes(value.effort)) value.effort = now.includes('high') ? 'high' : now[0] || ''
        paint()
        box.querySelector('[name="' + name + '-' + Object.keys(next)[0] + '"]')?.focus()
      }
      const load = !models[who]
      const options = offer.map(m => [m.id, m.name])
      const strengths = efforts.map(e => [e, e])
      if (!value.base) options.unshift(['', '选择模型'])
      if (!efforts.includes(value.effort)) strengths.unshift([value.effort, value.effort || '选择强度'])
      let notice, strength
      if (problem) notice = el('p', 'hint warn', problem)
      else if (load) notice = el('p', 'hint', '正在读取 ' + vendor(who) + ' 的模型…')
      else if (!known.length) notice = el('p', 'hint warn', '未找到可用的 ' + vendor(who) + ' 模型，请检查工具与强度设置。')
      else if (missing) notice = el('p', 'hint warn', '当前模型不在可用列表中，请确认该工具仍支持它。')
      else if (value.base && !efforts.length) notice = el('p', 'hint warn', '未获取到此模型的强度选项。')
      else if (value.base && value.effort && !efforts.includes(value.effort)) notice = el('p', 'hint warn', '当前强度不在可用列表中。')
      if (locked) {
        const level = locked === 'top' ? value.effort || '最高档' : locked
        strength = el('div', 'flex pref-field', el('span', 'fill', '推理强度'), '固定 · ' + level)
      } else if (efforts.length) strength = field('推理强度', name + '-effort', strengths, value.effort, effort => set({ effort }))
      box.replaceChildren(
        ...(offer.length ? [field(vendor(who) + ' 模型', name + '-base', options, value.base, base => set({ base }))] : []),
        ...[strength, notice].filter(Boolean))
      if (focus) box.querySelector('[name="' + focus + '"]')?.focus()
      if (load && problem === undefined) ask(who).then(() => box.isConnected && paint(''), error => box.isConnected && paint(error.message))
    }
    paint()
    return box
  }

  /** One of each. Picking a vendor that already has a place swaps the two. */
  function orderFields(order) {
    const box = el('div', 'form')
    const rows = {} // Models chosen here for vendors that have none yet.
    const paint = () => {
      const { vendors, third } = config()
      const options = extra => [...vendors.filter(v => v.installed || order.includes(v.id)).map(v => [v.id, v.name]), ...extra]
      const put = (at, id) => {
        const from = id && !(at === 1 && id === order[0]) ? order.indexOf(id) : -1
        if (from >= 0) order[from] = order[at]
        order[at] = id
        if (!order[0]) order[0] = order[1] // The first one was made the standby, and nobody was there to swap with.
        if (!order[1]) order[1] = order[0]
        if (order[2] === order[0] || order[2] === order[1]) order[2] = ''
        paint()
        box.querySelector('[name="order-' + at + '"]')?.focus()
      }
      const missing = [...new Set(order)].filter(id => id && !vendors.find(v => v.id === id).ready)
      const absent = vendors.filter(v => !v.installed).map(v => v.name)
      box.replaceChildren(
        field('开发', 'order-0', options([]), order[0], id => put(0, id)),
        field('审查', 'order-1', options([]).map(([id, name]) => [id, id === order[0] ? name + '（独立会话）' : name]), order[1],
          id => put(1, id)),
        ...(third ? [field('备用', 'order-2', options([['', '不用']]), order[2], id => put(2, id))] : []),
        el('p', 'hint', third ? '审查不可用时自动换用备用工具。开发额度用完时，可在「助理在办」切换。'
          : '升级项目的 Hive 引擎后可设置备用工具。'),
        ...(absent.length ? [el('p', 'hint', '这台机器没装 ' + absent.join('、') + '，装好登录后可选。')] : []),
        ...missing.map(id => modelFields(id, rows[id] ||= { base: '', effort: '' }, 'new-' + id)))
    }
    paint()
    return { box, changes: () => {
      const need = [...new Set(order)].filter(id => id && !config().vendors.find(v => v.id === id).ready)
      const open = need.find(id => !rows[id]?.base || !rows[id].effort)
      if (open) throw new Error('请给 ' + vendor(open) + ' 选好模型和强度。')
      return [{ id: 'order', value: order }, ...need.map(id => ({ id: id + '/default', value: join(id, rows[id].base, rows[id].effort) }))]
    } }
  }

  // Interactive roles use Orca's workspace-specific IDs, including models with no effort control.
  function roleFields(item) {
    const box = el('div', 'form')
    const agents = state.agents || []
    // Delegates can only use preferences for the tool running the lead's session.
    // Seed the draft from that lead, without recording a preference until Save.
    const team = item.delegated && config().cards?.teams?.find(t => t.roles.some(role => role.cards.includes(item.key)))
    const lead = team && team.roles.find(role => role.id === team.lead)
    const leaderSession = lead && config().items.find(i => i.kind === 'session' && lead.cards.includes(i.key))?.now
    const parent = leaderSession || state.session || {}
    const saved = item.now || parent
    const value = { agent: saved.agent || agents[0]?.id || '', model: saved.model || '', effort: saved.effort || '' }
    const available = () => agents.find(a => a.id === value.agent)?.models || []
    if (!value.model) value.model = available()[0]?.id || ''
    let problem
    const paint = () => {
      const models = available()
      const model = models.find(m => m.id === value.model)
      const efforts = model?.efforts || []
      problem = !models.length ? '这个工具没有可用模型，请换工具或刷新工作台。'
        : !model ? '已保存的模型不可用，请重新选择。'
          : value.effort && !efforts.includes(value.effort) ? '已保存的推理强度不可用，请重新选择。' : ''
      const change = (name, next) => {
        value[name] = next
        if (name === 'agent') {
          const saved = item.mine?.agent === next && available().find(m => m.id === item.mine.model)
          const preset = saved && (!item.mine.effort || saved.efforts.includes(item.mine.effort))
            ? item.mine : item.defaults?.[next]
          value.model = preset?.model || available()[0]?.id || ''
          value.effort = preset?.effort || ''
        } else if (name === 'model') value.effort = ''
        paint()
        box.querySelector('[name="session-' + name + '"]')?.focus()
      }
      const pick = (label, name, options) => {
        if (!options.some(([id]) => id === value[name])) options.unshift([value[name], value[name] + '（不可用）'])
        return field(label, 'session-' + name, options, value[name], next => change(name, next))
      }
      const mismatch = item.delegated && parent.agent && value.agent !== parent.agent
      const leadTool = agents.find(a => a.id === parent.agent)?.name || parent.agent
      box.replaceChildren(
        pick('会话工具', 'agent', agents.map(a => [a.id, a.name])),
        ...(models.length ? [pick('模型', 'model', models.map(m => [m.id, m.name]))] : []),
        ...(model && (efforts.length || value.effort)
          ? [pick('推理强度', 'effort', [['', '默认'], ...efforts.map(e => [e, e])])] : []),
        ...(problem ? [el('p', 'hint warn', problem)] : mismatch
          ? [el('p', 'hint warn', (lead?.title || '负责人') + ' 当前使用 ' + leadTool + '，从该工具派工时不会使用此偏好。')] : []))
    }
    paint()
    return { box, changes: () => {
      if (problem) throw new Error(problem)
      return [{ id: item.id, value: { ...value } }]
    } }
  }

  function editor(item, done, profile, origin) {
    let fields
    if (item.id === 'order') fields = orderFields([...item.now])
    else if (item.kind === 'session') fields = roleFields(item)
    else {
      const value = split(item.vendor, item.now)
      fields = { box: modelFields(item.vendor, value, 'model'), changes: () => {
        if (!value.base || !value.effort) throw new Error('请选好模型和强度。')
        return [{ id: item.id, value: join(item.vendor, value.base, value.effort) }]
      } }
    }
    const error = el('p', 'bad')
    error.setAttribute('role', 'alert')
    error.hidden = true
    const go = async () => {
      try {
        await save(fields.changes())
        if (fields.box.isConnected) done()
      } catch (reason) {
        error.textContent = reason.message
        error.hidden = false
      }
    }
    fields.box.addEventListener('change', () => { error.hidden = true })
    const role = item.kind === 'role'
    const note = item.kind === 'session'
      ? el('p', 'hint', item.team && (item.mine ? '本机设置优先。团队岗位预设为 ' + say(item, item.team) + '。' : '当前使用团队岗位预设。'),
        item.delegated
        ? '派工偏好仅在负责人使用同一工具、且工具支持指定子任务模型时生效。保存不会发起派工。'
        : '用于工作台新建的岗位会话。' + (item.cards.length > 1 ? item.cards.join('、') + ' 共用此设置。' : ''))
      : role && el('p', 'hint', origin && origin + ' · ', item.key + '.md', item.review && ' · 用于独立审查', item.tiers?.length > 0 &&
        ' · 可按需使用' + item.tiers.map(t => tiers[t]).join('和') + '。固定后仅用所选模型和强度。')
    return el('div', 'form pref-edit', profile?.job && !profile.workProfile && el('p', '', profile.job),
      profile?.note && el('p', 'hint', profile.note), note, fields.box, error, el('div', 'tools finish', button('取消', 'secondary', done),
      button(item.kind === 'session' ? '保存到本机' : role && !item.fixed ? '固定到本机' : '保存', 'primary', go)))
  }

  /** Keep a team edit separate from a local override, even when both are visible. */
  function projectSettings(rules, saved) {
    const stage = rules.find(rule => rule.id === 'pr_stage')
    const stages = [['1', '起始分支，手动合并'], ['2', '起始分支，自动合并'],
      ['3', 'main，手动合并'], ['4', 'main，自动合并']]
    const fields = []
    const list = el('div', 'setting-list')
    const info = el('p', 'hint')
    const message = el('p', 'bad')
    message.setAttribute('role', 'alert')
    const branch = state.project.branch || '当前分支'
    const status = el('p', 'good', saved && '已写入 ' + branch + ' 的 workflow/config.toml，尚未提交。')
    status.setAttribute('role', 'status')
    const apply = button('保存到项目', 'primary', async () => {
      const changes = []
      for (const { rule, input } of fields) {
        if (!edited(rule, input)) continue
        if (!input.checkValidity()) {
          limits.open = true
          input.reportValidity()
          return
        }
        changes.push({ id: rule.id, value: Number(input.value) })
      }
      try { await save(changes, true) } catch (error) { message.textContent = error.message }
    })
    const cancel = button('取消', 'secondary', () => {
      for (const { rule, input } of fields) input.value = rule.now ?? ''
      update()
    })
    const summary = el('p', 'hint')
    const actions = el('div', 'pref-confirm', summary, message, el('div', 'tools finish', cancel, apply))
    const edited = (rule, input) => input.value === '' ? rule.now != null || input.validity.badInput : Number(input.value) !== rule.now
    const update = () => {
      const edits = fields.filter(({ rule, input }) => edited(rule, input))
      message.textContent = ''
      actions.hidden = !edits.length
      status.hidden = !saved || edits.length > 0
      summary.textContent = '将修改 ' + branch + ' 的 workflow/config.toml（' + edits.length + ' 项）。提交并推送后团队可用。'
      const selected = stage && fields[0].input.value
      info.textContent = ({
        1: '新任务向启动时所在的分支提交 PR，等待手动合并。',
        2: '新任务自动合回起始分支。main、master 和值守任务仍需手动合并。',
        3: '新任务从 origin/main 开始，向 main 提交 PR，等待手动合并。',
        4: '新任务从 origin/main 开始，自动合入 main。值守任务仍需手动合并。'
      })[selected] || (stage ? '选择合并方式后，新任务将按该规则交付。' : '当前引擎不支持设置 PR 合并策略。')
      info.classList.toggle('warn', selected === '4' || selected === '2')
    }
    if (stage) {
      if (stage.now == null) stages.unshift(['', stage.explicit ? '值无效' : '沿用旧规则'])
      const input = menu(stage.label, stage.id, stages, String(stage.now ?? ''), update)
      fields.push({ rule: stage, input })
      list.append(el('div', 'setting-row', el('span', 'fill', stage.label), input))
    }
    const limits = fold('limits', '运行限制')
    for (const rule of rules.filter(r => r !== stage)) {
      const input = el('input')
      Object.assign(input, { name: rule.id, type: 'number', value: rule.now ?? '', min: rule.min, max: rule.max,
        step: rule.step, required: true, oninput: update, placeholder: '值无效' })
      input.setAttribute('aria-label', rule.label + '（' + rule.unit + '）')
      input.title = rule.id
      fields.push({ rule, input })
      limits.append(el('div', 'setting-row pref-number', el('span', 'fill', rule.label, !rule.explicit && el('small', '', ' 默认')),
        input, el('span', 'muted', rule.unit)))
    }
    list.append(limits)
    update()
    return el('section', 'form', el('h2', '', '任务与交付', el('small', '', '团队')), list, info, actions, status)
  }

  function row(item, title, context = '', profile) {
    const box = el('div', 'setting-row pref')
    const session = item.kind === 'session'
    const error = el('p', 'bad')
    error.setAttribute('role', 'alert')
    const settle = async action => {
      try { await action() } catch (reason) { error.textContent = reason.message }
    }
    const value = say(item, item.now)
    const subtitle = [profile?.label !== title && profile?.label, context].filter(Boolean).join(' · ')
    if (item.id === 'parallel') {
      const options = Array.from({ length: 9 }, (_, i) => [String(i + 1), i + 1 + ' 条'])
      if (!options.some(([id]) => id === String(item.now))) options.push([String(item.now), value])
      const control = menu(title, item.id, options, String(item.now), async n => {
        error.textContent = ''
        await settle(() => save([{ id: item.id, value: Number(n) }]))
        if (error.textContent) control.value = String(listed(config(), item.id).now)
      })
      box.append(el('div', 'flex', el('span', 'fill', title), control))
    } else if (item.readonly) {
      box.append(el('div', 'flex', el('span', 'pref-label', title, subtitle && el('small', '', subtitle)),
        el('span', 'pref-value fill', value)), el('small', '', item.readonly))
      return box
    } else {
      const role = item.kind === 'role'
      const origin = session && item.team ? (item.mine ? '本机已设置' : '团队岗位预设')
        : role && (item.fixed ? (item.mine != null ? '本机固定' : item.followsModel ? '强度由团队定，模型跟默认档' : '团队固定')
          : item.tiers?.length ? '默认档 · 可提档' : '跟随默认档')
      const note = [subtitle, origin].filter(Boolean).join(' · ')
      const description = profile && !item.followsModel ? subtitle : note
      const label = el('span', 'pref-label', title, description && el('small', '', description))
      const target = context && !profile && title !== item.label ? item.label + '，' + title : title
      const toggle = button('更改' + target + '，当前为' + value + (note ? '，' + note : ''), 'pref-toggle', () => {
        const edit = box.querySelector('.pref-edit')
        if (edit) {
          edit.remove()
          toggle.focus()
          changed() // Another session may have changed it meanwhile.
        } else {
          box.append(editor(item, () => toggle.click(), profile, origin))
          box.querySelector('select')?.focus()
        }
        toggle.setAttribute('aria-expanded', String(!edit))
      }, label, session && item.team && item.now ? sessionSummary(item.now) : el('span', 'pref-value fill', value))
      if (role) toggle.title = item.key + '.md'
      if (session) toggle.title = [item.cards.map(key => key + '.md').join('、'), item.team && value].filter(Boolean).join('\n')
      toggle.name = 'pref-' + item.id
      toggle.setAttribute('aria-expanded', 'false')
      box.append(toggle)
    }
    const preset = item.team == null ? '' : say(item, item.team)
    if (item.mine != null) {
      const reset = () => settle(() => save([{ id: item.id, value: null }]))
      const keep = () => settle(() => act('keep', { item: item.id }))
      const role = item.kind === 'role', clearTier = item.kind === 'tier' && !preset
      const resetLabel = session ? (preset ? '恢复岗位预设' : item.delegated ? '清除偏好' : '跟随新会话')
        : clearTier ? '清除本机档位' : role && !item.teamFixed ? '取消固定' : '恢复预设'
      const note = session ? (item.delegated ? '本机派工偏好' : '本机已设置')
        : role && !item.teamFixed ? '取消后跟随默认档' : '本机已修改' + (preset && '，预设是 ' + preset)
      const restore = (session || role || clearTier || preset) && button(moved(item) && preset ? '用新预设' : resetLabel, 'link', reset)
      box.append(moved(item) ? el('div', 'flex pref-state',
        el('small', 'warn', '预设从 ' + say(item, item.was) + ' 变为 ' + (preset || say(item, null))),
        restore, button('保留我的', 'link', keep))
        : el('div', 'flex pref-state', el('small', '', note), restore))
    } else if (!session && item.kind !== 'role' && !same(item.team, item.now)) {
      box.append(el('small', '', '跟随本机默认档' + (preset && ' · 预设 ' + preset)))
    }
    box.append(error)
    return box
  }

  function personalSettings(items) {
    const find = id => items.find(item => item.id === id)
    const order = find('order')
    const list = el('div', 'setting-list', row(find('parallel'), '并行数量'), row(order, 'AI 分工'))
    return el('section', 'form', el('h2', '', '自动任务', el('small', '', '本机')), list,
      el('p', 'hint', '本机设置由各分支共用，下次启动或续跑时生效。'))
  }

  // One entry per card. Independent review tries the reviewer, then backup,
  // then the developer's reviewer. Only the nested controls use vendor-specific IDs.
  function modelSettings({ items, cards = {} }, rows, selection, skills) {
    const [writer, reviewer, backup] = items.find(item => item.id === 'order').now
    const groups = new Map()
    for (const item of items) {
      if (!item.vendor && item.kind !== 'session') continue
      if (!groups.has(item.key)) groups.set(item.key, [])
      groups.get(item.key).push(item)
    }
    const control = (item, title, context, profile) => {
      const cached = rows.get(item.id)
      // Saving one use of a role must not discard edits to another.
      if (cached && same(cached.item, item) && cached.title === title && cached.context === context &&
        same(cached.profile, profile)) return cached.node
      const node = row(item, title, context, profile)
      rows.set(item.id, { item, title, context, profile, node })
      return node
    }
    const model = (key, profile) => {
      const group = groups.get(key)
      if (group[0].kind === 'session') {
        const item = group[0]
        return control(item, profile?.title || key, '', profile || { label: item.label })
      }
      const review = key === 'reviewer'
      const priority = review ? [reviewer, backup, writer] : [writer, backup]
      group.sort((a, b) => priority.indexOf(a.vendor) - priority.indexOf(b.vendor))
      const first = group[0]
      if (!profile && first.kind === 'role') profile = { title: key, label: first.label }
      const title = profile?.title || first.label
      if (group.length === 1) {
        const context = first.vendor === backup ? '仅备用' : review && first.vendor !== writer ? '独立审查' : ''
        return control(first, title, context, profile)
      }
      const summary = el('span', 'pref-label', title,
        el('small', '', [profile?.label !== title && profile?.label, '含备用'].filter(Boolean).join(' · ')))
      const entry = fold('model-' + key, summary, '', group.some(moved))
      entry.classList.add('model-options')
      entry.querySelector('summary').append(el('span', 'pref-value fill', say(first, first.now)))
      if (profile?.job) entry.append(el('p', 'pref-note', profile.job))
      if (profile?.note) entry.append(el('p', 'hint pref-note', profile.note))
      for (const item of group) {
        const use = review ? (item.vendor === reviewer ? '独立审查' : item.vendor === backup ? '备用审查' : '开发工具审查')
          : item.vendor === writer ? '开发' : '备用'
        entry.append(control(item, use, vendor(item.vendor)))
      }
      if (review) entry.append(el('p', 'hint pref-note', '首选工具不可用时，按这里的顺序尝试下一项。'))
      return entry
    }
    const defaults = el('div', 'setting-list')
    for (const [key, group] of groups) if (['default', 'tier'].includes(group[0].kind)) defaults.append(model(key))
    const section = el('section', 'form role-settings')
    section.setAttribute('data-pane', 'models')
    if (!cards.teams?.length && cards.skillTeams?.length) {
      cards = { ...cards, teams: cards.skillTeams }
      section.append(el('p', 'hint', '当前项目缺少团队目录，按内置岗位分组，模型仍按卡设置。'))
    }
    section.append(...window.hiveTeams({ el, button, fold, cards, groups, model, selection, moved, writer, skills }))
    if (cards.issue) section.append(el('p', 'hint warn', cards.issue))
    if ([writer, backup].includes('gemini')) section.append(el('p', 'hint',
      'Antigravity 的开发子任务沿用 Tech Lead（技术负责人）的模型和强度。'))
    if (defaults.children.length) section.append(el('div', 'form',
      el('h2', '', '通用档位', el('small', '', '本机')), defaults, el('p', 'hint', '自动开发时，未固定模型的岗位使用默认档。支持提档的岗位还可用强档或最高档。')))
    const reference = el('div', 'setting-list')
    for (const [id, roles, label, hint] of [
      ['manual', cards.manual, '手动岗位', '沿用启动该岗位的会话设置。'],
      ['other', cards.other, '其他流程', '这些岗位不参与当前的自动开发流程。']
    ]) {
      if (cards.teams?.length || !roles?.length) continue
      const remaining = roles.filter(card => !groups.has(card.key))
      if (!remaining.length) continue
      const group = fold('cards-' + id, label, remaining.length + ' 个岗位')
      group.append(el('p', 'hint pref-note', hint), el('ul', 'role-names', remaining.map(card => {
        return el('li', '', card.key || card.label, card.label !== card.key && el('small', '', card.label),
          skills.control({ id: card.key, label: card.label }))
      })))
      reference.append(group)
    }
    if (reference.children.length) section.append(el('div', 'form',
      el('h2', '', '其他岗位卡'), reference))
    section.append(button('通过 Hive 会话更改团队预设', 'link pref-team', teamForm))
    return section
  }

  function section() {
    // Model availability can differ between projects. Ask only when the model editor opens.
    models = {}
    asked = {}
    expanded = new Set()
    const holder = el('div', 'prefs')
    const board = state.board
    const skills = window.hiveSkills({ state, el, button, select, request, busy, show, dialog })
    const rows = new Map(), selection = {}
    let team, personal, model, extra, previous
    const tasks = c => c.items.filter(item => item.id === 'parallel' || item.id === 'order')
    const modelsFor = c => c.items.filter(item => item.vendor || item.kind === 'session' || item.id === 'order')
    const clear = () => {
      team = personal = model = extra = previous = undefined
      rows.clear()
      holder.replaceChildren(...(board === state.board ? [skills.node] : []))
    }
    const paint = () => {
      const c = config()
      if (!c || board !== state.board) return clear()
      if (!previous) holder.replaceChildren(skills.node)
      // A personal save must not discard an unfinished team form, and vice versa.
      if (!team || !same(previous.project, c.project)) {
        const fresh = projectSettings(c.project || [], previous && c.teamDigest)
        if (team) team.replaceWith(fresh)
        else holder.append(fresh)
        team = fresh
      }
      if (!personal || !same(tasks(previous), tasks(c))) {
        const fresh = personalSettings(c.items)
        if (personal) personal.replaceWith(fresh)
        else holder.append(fresh)
        personal = fresh
      }
      if (!model || !same(modelsFor(previous), modelsFor(c)) || !same(previous.cards, c.cards)) {
        if (!same(previous?.vendors, c.vendors) || !same(previous?.cards, c.cards) ||
          !same(previous?.items.find(i => i.id === 'order'), c.items.find(i => i.id === 'order'))) rows.clear()
        const fresh = modelSettings(c, rows, selection, skills)
        if (model) model.replaceWith(fresh)
        else holder.append(fresh)
        model = fresh
      }
      if (extras) {
        const fresh = extras(c, save, { modelFields, split, join, say, fold })
        if (extra && !fresh) extra.remove()
        else if (!extra && fresh) holder.append(fresh)
        else if (extra && extra !== fresh) extra.replaceWith(fresh)
        extra = fresh
      }
      previous = c
    }
    paint()
    const load = async () => {
      const key = state.project?.key
      busy(true)
      try {
        const reply = await request('config')
        if (board !== state.board || key !== state.project?.key) return
        board.config = reply.config
      } catch (error) {
        clear()
        return holder.append(el('div', 'form', el('p', 'hint warn', error.recheck ? '没读到，先按上面的「重新读取」。' : error.message),
          /写坏了/.test(error.message) && el('div', 'tools', button('让 AI 修', 'secondary', () => repairForm(error.message)))))
      } finally { busy(false) }
      changed()
    }
    return { load, loadSkills: skills.load, repaint: paint, node: holder }
  }

  const stale = () => (config()?.items || []).some(moved)

  /** Tasks that wait for quota and can go on with another vendor. `bare`: its card already names it and says when. */
  function waiting(task, ask, bare) {
    const go = button('换 ' + task.to + ' 接着写', 'secondary', () => ask(task))
    if (bare) return el('div', 'flex', go)
    const at = task.at && new Date(task.at * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
    return el('div', 'flex', el('div', 'fill', task.name, el('small', 'warn', (task.by || '写的那家') + ' 没额度' + (at ? '，' + at + ' 再续' : ''))),
      go)
  }

  return { section, stale, waiting }
}
