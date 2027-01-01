// One project policy for shifts and manual Work. Always read again before editing.
// Template changes apply to future orders. The engine checks the revision on each save.
window.hiveAssistant = ({ state, el, button, icon, select, request, duty, levels, scope, changed, display, close, hint, field, box, reporter, input }) => {
  const head = (label, back = close) => el('div', 'page-head',
    button('返回', 'link', back, icon('back'), '返回'), el('h2', '', label))
  const grade = p => levels[p.level - 1]?.[1] || levels[0][1]
  const entry = (label, text, glyph, open) => button(label, 'menu-line', open, icon(glyph),
    el('div', 'fill', el('strong', '', label), el('small', '', text)), icon('right'))

  async function openPage(title, op, render, back = close) {
    const pending = el('div', 'form full-page', head(title, back), hint('正在核对…'))
    display(pending)
    try {
      const data = await request(op)
      if (pending.isConnected && pending.closest('dialog')?.open) render(data)
    } catch (error) {
      if (pending.isConnected) pending.lastChild.replaceWith(el('p', 'warn', error.message),
        button('重试', 'secondary', () => openPage(title, op, render, back)))
    }
  }

  function configure() {
    return openPage('助理授权', 'flow-options', ({ policy }) => {
      const body = el('div', 'form full-page permissions', head('助理授权', duty.settings))
      const { node, run } = reporter()
      const paused = box('暂停本项目 Work 的后台推进', policy.paused)
      const editable = policy.unified && !policy.unavailable && !state.project.taskCopy
      const acceptance = box('交回后由我验收', policy.acceptance !== false)
      const discovery = box('提示我可以交办的原单', policy.discovery)
      const automatic = [['bug', '本版小 Bug'], ['todo', '目标明确的个人待办'], ['question', '给我的提问（只拟回复）']]
      const choices = automatic.map(([key, label]) => box(label, !!policy.scope?.includes(key)))
      const range = el('div', 'flow-grid', hint('只接归你一人、尚未处理的原单。不选类别就只提醒。'), choices)
      const none = hint('L1 只巡查和提醒。交给助理后才开始。')
      const minutes = [...new Set([5, 10, 15, 20, 30, policy.every || 15])].sort((a, b) => a - b)
      const every = select('巡查间隔', minutes.map(m => [String(m), '每 ' + m + ' 分钟']), String(policy.every || 15))
      let level = policy.level || 1
      function sync() {
        range.hidden = level === 1
        none.hidden = !range.hidden
        if (level === 1) for (const choice of choices) choice.firstChild.checked = false
      }
      sync()
      const reset = editable && policy.projectLost && box('退出旧项目自主交付，退回 L1', false)
      if (reset) {
        body.append(el('h3', '', '原项目委托待核对'),
          el('p', 'warn', '旧授权无法沿用，现已按 L1 暂停自动接单。'),
          hint('需要恢复项目自主交付时，请维护人核实原件和验收程序后重新绑定。'),
          hint('如需退出，先在「助理在办」核实并接回未完的项目委托。退出会保留历史记录，之后可重新选择助理等级。'), reset)
      } else if (editable) {
        const items = el('div', 'flow-grid', levels.map(([id, text]) => {
          const option = Object.assign(el('input'), { type: 'radio', name: 'level', value: id, checked: level === Number(id) })
          option.onchange = () => { level = Number(id); sync() }
          return el('label', 'level-option', option, el('span', '', el('strong', '', text), el('small', '', scope[id])))
        }))
        items.setAttribute('role', 'radiogroup')
        items.setAttribute('aria-label', '助理授权')
        body.append(el('h3', '', '允许助理做到哪一步？'), hint('手动交办和值守接单共用这个等级。已交办的 Work 保持原授权。'),
          policy.broken ? el('p', 'warn', '原授权无法使用，已回到 L1。核对后保存才能重新开启自动接单。') : '',
          policy.projectBound ? hint('本项目已单独启用自主交付，L3 也会允许按已核实的原件和验收程序交本机候选。') : '',
          items, acceptance, hint('关闭后，新 Work 交回结果即结束。飞书原单仍需你确认。'),
          el('h3', 'section-label', '值守时自动接单'), range, none, field('巡查间隔', every), discovery,
          hint('对外发送、合并、发布和关闭原单仍需另行确认。'))
      } else {
        body.append(el('p', 'warn', policy.unavailable || '请在项目主工作区升级引擎后再设置助理授权。现有工作仍可查看。'))
      }
      const save = button('保存设置', 'primary', () => run(async () => {
        const data = reset ? { level: 1, expected: policy.revision, watchOnly: true, acceptance: true, scope: [], discovery: false }
          : editable ? { level, every: Number(every.value), expected: policy.revision, acceptance: acceptance.firstChild.checked,
          discovery: discovery.firstChild.checked, scope: automatic.filter((_, i) => choices[i].firstChild.checked).map(([key]) => key) } : {}
        const updateGrant = editable && (!reset || reset.firstChild.checked)
        const reply = await request(updateGrant ? 'flow-policy' : 'flow-pause', { confirm: true, paused: paused.firstChild.checked, ...updateGrant && data })
        state.board.flowPolicy = reply.policy
        close()
        await duty.load()
        await changed(null, '已保存值守与授权')
      }))
      if (reset) {
        const refresh = () => {
          save.disabled = !reset.firstChild.checked && paused.firstChild.checked === !!policy.paused
          save.textContent = reset.firstChild.checked ? '确认退出并保存' : '保存设置'
          save.setAttribute('aria-label', save.textContent)
        }
        reset.firstChild.onchange = paused.firstChild.onchange = refresh
        refresh()
      }
      body.append(el('div', 'section-label flow-grid', paused,
        hint('暂停后不派新步骤。在途会话仍可交回，值守巡查另由开关控制。')), node, el('div', 'tools finish', save))
      display(body)
    }, duty.settings)
  }

  function stepsEditor(template, roles, steps = template.steps) {
    const root = el('div', 'flow-grid template-steps')
    const lines = el('div', 'flow-grid')
    const options = [...roles.map(r => [r.card, r.label]), ['tool.inspect', '汇总本机进度'], ['tool.document', '整理文档']]
      .filter(([id]) => template.id !== 'follow' || ['assistant', 'tester', 'tool.document'].includes(id))
    const rows = []
    const add = button('添加办理步骤', 'link', () => insert({ target: 'assistant', goal: '' }).focus(), icon('add'), '添加步骤')
    const reset = button('恢复默认步骤', 'link', () => replace(template.defaults))
    function refresh() {
      rows.forEach(({ row, label, goal, owner, earlier, remove }, i) => {
        label.textContent = '第 ' + (i + 1) + ' 步'
        goal.setAttribute('aria-label', label.textContent + ' 交件说明')
        owner.setAttribute('aria-label', label.textContent + ' 经办')
        const fixed = template.locked || template.id === 'follow' && !i
        owner.disabled = fixed
        earlier.hidden = fixed || i === 0 || template.id === 'follow' && i === 1
        remove.hidden = fixed || rows.length === 1
        row.dataset.step = String(i + 1)
      })
      add.hidden = template.locked || rows.length >= 16
    }
    function insert(step) {
      const list = step.target === 'record' ? [['record', '原执行回执']] : [...options]
      if (!list.some(([id]) => step.target === id)) list.unshift([step.target, '不可用 · ' + step.target])
      const owner = select('经办', list, step.target)
      const goal = input('交件说明', step.goal, '要交回什么？', 600)
      const label = el('strong', 'fill')
      const earlier = button('上移', 'link', () => {
        const i = rows.indexOf(item)
        if (i <= 0) return
        lines.insertBefore(row, rows[i - 1].row)
        rows.splice(i - 1, 0, rows.splice(i, 1)[0])
        refresh()
      })
      const remove = button('移除步骤', 'link', () => {
        rows.splice(rows.indexOf(item), 1)
        row.remove()
        refresh()
      })
      const row = el('div', 'flow-box flow-grid', el('div', 'flex', label, earlier, remove), owner, goal)
      const item = { row, owner, goal, earlier, remove, label }
      rows.push(item)
      lines.append(row)
      refresh()
      return goal
    }
    function replace(steps) {
      rows.length = 0
      lines.replaceChildren()
      for (const s of steps) insert(s)
    }
    replace(steps)
    root.append(lines, el('div', 'tools', add, reset))
    return { node: root, value: () => rows.map(({ owner, goal }) => ({ target: owner.value, goal: goal.value.trim() })) }
  }

  function templates() {
    return openPage('办理模板', 'flow-templates', catalog)
  }
  function catalog(data) {
    const body = el('div', 'form full-page templates', head('办理模板'),
      hint('一份模板规定一类事情先做什么、谁来做、怎么检查。已交办的 Work 保留当时的步骤。'))
    for (const t of data.templates) body.append(entry(t.name, t.intro, 'sheets', () => edit(t)))
    display(body)

    function edit(t) {
      const { node, run } = reporter()
      const steps = stepsEditor(t, data.roles)
      const save = button('保存模板', 'primary', () => run(async () => {
        const updated = await request('flow-template-save', { confirm: true, template: t.id, version: t.version, steps: steps.value() })
        catalog(updated)
      }))
      display(el('div', 'form full-page flow', head(t.name, () => catalog(data)), hint(t.intro),
        hint('本项目 · 第 ' + t.version + ' 版' + (t.locked ? ' · 必要的岗位、顺序和独立检查不可删除。' : '')),
        steps.node, node, el('div', 'tools finish', save)))
    }
  }
  return { head, entry, grade, configure, templates, stepsEditor }
}
