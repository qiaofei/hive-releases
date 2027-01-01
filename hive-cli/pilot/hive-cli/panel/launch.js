// Only match an explicit Hive entry at the beginning. Keep the user's words and Hive's own
// routing intact, unless the person picks who takes it: that name then goes in front of the words.
window.hiveLaunch = ({ state, el, select, button, named, sessionFields }) => {
  const commands = [
    // Specific queries and follow-ups take precedence over 开发, 验收 and role names.
    ['assistant', /^(?:查进度|进度|开发完了吗|能否开工|查岗位|谁负责值班|PR\s*审批人归谁管|看待办|记一下|DB-\d+|R-\d+)/i],
    ['assistant', /^(?:(?:协同|自动|自主|一起|帮我)?值班|项目助理|值守|nightwatch|交付助理|守望者|守夜人|接班|停止值班|无人值守这个表|只值守\s*PR|Watcher|Delivery Assistant|Duty Coordinator)/i],
    ['assistant', /^(?:巡视|patrol|催一下|催办|看看大家手上的活)/i],
    ['approver', /^(?:(?:批|审批|复审)\s*PR|PR\s*审批人|Approver|哪些 PR 等我批)/i],
    ['product-review', /^(?:产品评审|产品验收)/],
    ['researcher', /^产品研究员/], ['requirements', /^需求分析师/], ['designer', /^交互设计师/],
    ['project-manager', /^(?:项目经理|项目(?=\s|$))/],
    ['assistant', /^(?:建立|初始化|补充|完善|整顿|整理)项目知识库/],
    ['documents', /^(?:(?:检查|盘点|查看|维护|更新)项目知识库|(?:维护|更新)团队规范|文档管理员|整理飞书目录|发布定稿)/], ['optimizer', /^(?:复盘|分析一下\s*bug)/i],
    ['setup', /^配环境/],
    ['pm', /^(?:产品经理|开发(?!环境|版)|做需求|修一下|修\s*bug|验收没过接着修|(?:bug|发现|#)\s*\d+|NO\.\d+)/i],
    ['tester', /^(?:测试负责人|复测|测一下|看界面|深度测试|回归|全量回归|准备测试环境|维护测试用例|整理用例|盘点测试覆盖|用例够不够|只测|验收|性能测试|(?:性能或)?压力测试|安全测试)/],
    ['manager', /^(?:探索|排版本|收版本|这版收了|需求发布|理需求|分需求|(?:调研|需求|发布|收口)(?=\s|$)|DY-\d+|S\d+(?![\w-]))/i]
  ]
  function entry(text) {
    const words = text.trimStart().replace(/^[/$]hive\s+/i, '')
    const id = words.match(/^岗位\s+([a-z][a-z0-9-]*)(?=[，,\s]|$)/)?.[1]
    return id || commands.find(([, pattern]) => pattern.test(words))?.[0]
  }

  return (form, action, preset) => {
    const { config, sessionCards } = state.board
    const available = (config?.items || []).filter(item => item.kind === 'session' && !item.delegated && !item.readonly)
    const roles = (config?.cards?.teams || []).flatMap(team => team.roles)
    const title = item => {
      const role = roles.find(r => r.cards.includes(item.key))
      return [role?.title || item.key, item.label].join(' · ')
    }
    const words = action === 'chat' && !preset && form.querySelector('textarea[name=text]')
    const container = el('div', 'form')
    let session, chosen = ''
    const taskCard = () => preset || chosen || (words ? entry(words.value) : sessionCards?.[action])
    const find = () => {
      const key = taskCard()
      return available.find(item => item.cards.includes(key))
    }
    const preview = () => {
      const item = find()
      session = { ...(item?.now || state.session), pinned: !!item?.now }
      if (item && action === 'chat') session.card = item.key
      const swap = button('更换', 'link', () => {
        session.once = true
        // Let someone repair an unavailable saved agent or model for this launch only.
        const agent = state.agents.find(a => a.id === session.agent)
        if (!agent) Object.assign(session, state.session)
        else {
          const model = session.model ? agent.models.find(m => m.id === session.model) : agent.models[0]
          if (!model) session.model = ''
          if (!model?.efforts.includes(session.effort)) session.effort = ''
        }
        container.replaceChildren(sessionFields(session), el('div', 'flex', el('p', 'hint fill', '只改这一次。'),
          button('恢复', 'link', preview)))
      })
      const line = el('div', 'flex', el('span', 'fill', '用 ' + named(session)), swap)
      const note = item?.now && !chosen && el('p', 'hint', title(item) + ' 的模型设置')
      container.replaceChildren(...[note, line].filter(Boolean))
    }
    if (words && available.length) {
      const direct = available.filter(item => !['patrol', 'nightwatch', 'watcher'].includes(item.key))
      const menu = select('role-model', [['', '让 Hive 看着分'], ...direct.map(item => [item.key, title(item)])],
        '', value => { chosen = value; preview() })
      menu.setAttribute('aria-label', '交给谁')
      form.append(el('label', '', '交给谁', menu))
      words.addEventListener('input', () => {
        if (!chosen && !session.once && find()?.key !== session.card) preview()
      })
    }
    preview()
    form.append(container)
    return body => {
      if (chosen) {
        const picked = available.find(i => i.key === chosen)
        const name = picked.project ? '岗位 ' + chosen : chosen === 'setup' ? '配环境' : picked.entry || picked.label
        body.text = name + '，' + body.text
      }
      return action === 'chat' ? { ...session, taskCard: taskCard() || '' } : session
    }
  }
}
