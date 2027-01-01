// Work views are local to the selected repository. Never expose arbitrary bridge operations to the frame.
const clean = value => typeof value === 'string' && /^[a-z0-9][a-z0-9_.:/-]{0,191}$/i.test(value) ? value : undefined
const states = new Map([
  ['working', '会话还在跑'], ['blocked', '会话停住，在等人'], ['waiting', '会话在等回复'],
  ['done', '会话这一轮说完了，核实交回结果'], ['closed', '会话已关，可以回到会话接着办']
])

export function locator(data) {
  return { chat: clean(data?.sessionId), terminal: clean(data?.terminalId), operation: clean(data?.operationId) }
}

// A session may have stopped since the last checkpoint. Keep its author and the handback obligation.
function clearStoppedHandler(item, live) {
  // A planner or independent checker can still be working after the coordinator's chat closed.
  if (item.stageLabel || !item.handler || !(item.closed || live === 'closed' || live === 'done')) return
  const previous = item.handler
  item.handler = ''
  return previous
}

/** How each chat is doing right now. Its id never goes to the panel. Of its words, only the title does. */
export async function presence(work, recents, look) {
  const rows = work?.rows || []
  const recorded = new Set(rows.map(row => row.chat))
  const state = async id => clean(id) ? (await look(id).catch(() => null))?.state || '' : ''
  const [chats] = await Promise.all([
    Promise.all(recents.filter(item => !recorded.has(item.chat || '-')).map(async item => ({ ...item, live: await state(item.chat) }))),
    ...rows.map(async row => {
      const { chat } = row
      delete row.chat
      if (chat && !row.closed) row.live = await state(chat)
      clearStoppedHandler(row, row.live)
    })
  ])
  // A closed tab linked to a Work can still be revealed from Orca history.
  return chats.filter(item => item.live !== 'closed' || item.currentWork).map(({ id, title, kind, about, at, live, job, unsure, blank, chat, terminal, currentWork }) =>
    ({ id, title, kind, about, at, live, job, unsure, ...(blank && { blank }), ...(currentWork && { currentWork }), reach: !!(chat || terminal) }))
}

// A chat gets its own tab back, open or closed. Orca refuses to resume one in a terminal while it keeps that chat.
// Only what has no chat left is resumed there, by the id its own tool keeps. Nothing is sent to either.
export async function goBack(item, { execute, look, visit }) {
  const chat = clean(item.chat)
  const seen = chat ? await look(chat).catch(() => null) : { state: 'closed' }
  // Never open a second copy of a conversation that may still be running.
  if (!seen?.state) throw new Error('没能确认原会话的状态，稍后再试，先别另开。')
  // Another workspace of the project may have taken the work over since, so the chat itself says where it is.
  const shown = chat && await visit.show(chat)
  const home = shown || seen.home || item.home
  const place = await visit.find(home)
  if (!place) throw new Error('这个会话的工作区已不在 Orca 里 · ' + home.split('::').at(-1))
  if (chat) {
    const closed = seen.state === 'closed'
    const name = '「' + (seen.title || item.title) + '」'
    await visit.open(place)
    // Selected last, because an opened workspace goes back to the tab it showed before.
    if (shown && await visit.show(chat, shown)) {
      return { message: '已在 ' + place.name + ' 打开会话' + name + (closed ? '，之前的内容都在。说一声「继续」它才会接着办。' : '。') }
    }
    if (shown || !closed) return { message: '已切到工作区 ' + place.name + '，会话在标签' + name + '。' }
  }
  if (clean(item.terminal) && await visit.focus(item.terminal)) return { message: '已切到这条工作的终端。' }
  if (!item.resume) throw new Error('会话已经关了。可在 Orca 的会话历史里找「' + item.title + '」。')
  const terminal = clean(await visit.resume(place, item.agent, item.resume))
  if (!terminal) throw new Error('没能重新打开原会话。可在 Orca 的会话历史里找「' + item.title + '」。')
  const saved = await execute({ op: 'work-resumed', workId: item.id, rev: item.rev, terminal }).then(() => true, () => false)
  await visit.focus(terminal)
  return { message: '已在 ' + place.name + ' 的终端里续开原会话，之前的内容都在。说一声「继续」它才会接着办。' +
    (saved ? '' : '这次没登记上，进展里仍会显示会话已关。') }
}

export async function workView(input, { execute, look, visit, verify, recents, signal }) {
  const { op, workId } = input
  if (op === 'work') {
    const { work } = await execute({ op }, signal)
    return { work, recent: await presence(work, recents, look) }
  }
  const chat = op === 'work-open' && recents.find(item => item.id === workId)
  if (chat) {
    await verify()
    return goBack(chat, { execute, look, visit })
  }
  if (typeof workId !== 'string' || !workId || workId.length > 540) throw new Error('请刷新工作进展。')
  const detail = await execute({ op: 'work-detail', workId }, signal)
  const { item } = detail
  if (!item || item.id !== workId || signal?.aborted) throw new Error('这条刚有变化，刷新后再看。')
  if (op === 'work-open') {
    if (!item.reach) throw new Error('没登记是哪个会话，点「详情」看它记了什么。')
    await verify()
    return goBack(item, { execute, look, visit })
  }
  // Only a registered session ID can be inspected. Do not copy the agent's words.
  if (item.rev && !item.closed) {
    const live = clean(item.chat) && (await look(item.chat).catch(() => null))?.state || ''
    detail.live = live
    const previous = clearStoppedHandler(item, live)
    if (previous) {
      // Match only the generated checkpoint, never a quote or a later event in the handover.
      const status = item.status + (item.responsible ? ' · 负责交回 ' + item.responsible : '')
      const author = previous + ' · ' + item.updated + '\n'
      detail.document = detail.document.replace('\n    ' + status + ' · 当前经办 ' + author, () =>
        '\n    上次记录 · ' + status + ' · 最近经办 ' + author)
    }
    const chat = !item.chat && item.reopened ? '会话已在终端里续开' : states.get(live) || '会话状态无法确认，请人工核对'
    detail.document += '\n    ' + (item.stageLabel ? '协调' + chat.split('，')[0] + '。开发和查证以分工回执为准。' : chat) + '\n'
  }
  if (op === 'work-detail') return detail
  if (op !== 'work-reclaim' || input.confirm !== true || input.stopped !== true || !workId.startsWith('job:') ||
      !item.rev || item.closed || item.rev !== input.rev || !item.stamp || item.stamp !== input.seen ||
      typeof input.evidence !== 'string' || !input.evidence.trim() || input.evidence.length > 360 || signal?.aborted) {
    throw new Error('这条刚有变化，重新打开详情再收。')
  }
  if (detail.live === 'working') throw new Error('会话还在跑，先回到会话里按停止。')
  await verify()
  if (signal?.aborted) throw new Error('已取消接回。')
  await execute({ op, workId, rev: item.rev, seen: item.stamp, confirm: true, evidence: input.evidence.trim() })
  return { message: '已收起。原单没有动。' }
}

const lookFirst = '先看「助理在办」和 Orca 里有没有新会话，别重复交办。'
export async function launchOnce({ booking, free, execute, verify, start }) {
  let launched, marker, checking = false, checked = false, attempted = false
  const send = (status, locator) => execute({ op: 'work-receipt', booking, status, locator, checked })
  try {
    await verify()
    if (booking) {
      checking = true
      await execute({ op: 'work-check', booking })
      checking = false
      checked = true
      await verify()
    }
    attempted = true
    launched = await start()
  } catch (error) {
    // A rejected or lost preflight might be a replay of a launch already in flight.
    // It does not authorize cancelling that launch or overwriting its receipt.
    if (checking) throw Object.assign(new Error('没确认开成。' + lookFirst), { unsure: true })
    const unknown = attempted && !error.notStarted
    if (unknown) error.unsure = true
    try {
      if (booking) await send(unknown ? 'unknown' : 'refused', error.locator)
      else if (unknown && free) marker = (await execute({ op: 'work-unknown', locator: error.locator }))?.key
    } catch {
      throw Object.assign(new Error((unknown ? '没确认开成' : '没开成') + '，这次也没记上。' + lookFirst), { unsure: true })
    }
    if (unknown && (booking || free)) {
      throw Object.assign(new Error('没确认开成。' + lookFirst), { unsure: true, marker })
    }
    throw error
  }
  if (booking) {
    try {
      await send('sent', { chat: clean(launched.chat), terminal: clean(launched.terminal), operation: clean(launched.operation) })
    } catch {
      throw Object.assign(new Error('会话开了，没记进「助理在办」。去 Orca 里看那个会话，别重复交办。'), { unsure: true })
    }
  }
  return launched.chat
}
