// Work views are local to the selected repository. Never expose arbitrary bridge operations to the frame.
const clean = value => typeof value === 'string' && /^[a-z0-9][a-z0-9_.:/-]{0,191}$/i.test(value) ? value : undefined
const states = new Map([
  ['working', '会话仍在工作'], ['blocked', '会话需要协助'], ['waiting', '会话在等回复'],
  ['done', '会话本轮已结束，核实交回结果'], ['closed', '会话已失联，先查在途工作']
])

export function locator(data) {
  return { chat: clean(data?.sessionId), terminal: clean(data?.terminalId), operation: clean(data?.operationId) }
}

// Orca cannot select one chat tab for a plugin. An open chat gets its workspace and the tab's name. A closed one is
// resumed by the id its own tool keeps, in a terminal of the workspace it worked in, and nothing is sent to it.
async function goBack(item, { execute, look, visit }) {
  const chat = clean(item.chat)
  const seen = chat ? await look(chat).catch(() => null) : { state: 'closed' }
  // Never open a second copy of a conversation that may still be running.
  if (!seen?.state) throw new Error('没能确认原会话的状态，稍后再试，先别另开。')
  const place = await visit.find(item.home)
  if (!place) throw new Error('这个会话的工作区已不在 Orca 里 · ' + item.home)
  if (seen.state !== 'closed') {
    await visit.open(place)
    return { message: '已切到工作区 ' + place.name + '，会话在标签「' + (seen.title || item.title) + '」。' }
  }
  if (clean(item.terminal) && await visit.focus(item.terminal)) return { message: '已切到这条工作的终端。' }
  if (!item.resume) throw new Error('会话已关，这条委托没记下续开编号。可在 Orca 的会话历史里找它。')
  const terminal = clean(await visit.resume(place, item.agent, item.resume))
  if (!terminal) throw new Error('没能续开原会话，请在 Orca 里核对。')
  const saved = await execute({ op: 'work-resumed', workId: item.id, rev: item.rev, terminal }).then(() => true, () => false)
  await visit.focus(terminal)
  return { message: '已在 ' + place.name + ' 的终端里续开原会话，之前的内容都在。说一声「继续」它才会接着办。' +
    (saved ? '' : '这次没登记上，进展里仍会显示会话已关。') }
}

export async function workView(input, { execute, look, visit, verify, signal }) {
  const { op, workId } = input
  if (op === 'work') return execute({ op }, signal)
  if (typeof workId !== 'string' || !workId || workId.length > 540) throw new Error('请刷新工作进展。')
  const detail = await execute({ op: 'work-detail', workId }, signal)
  const { item } = detail
  if (!item || item.id !== workId || signal?.aborted) throw new Error('请重新核对交接单。')
  if (op === 'work-open') {
    if (!item.reach) throw new Error('这条工作没有登记会话，请查看交接单。')
    await verify()
    return goBack(item, { execute, look, visit })
  }
  // Only a registered session ID can be inspected. Do not copy the agent's words.
  let state
  if (item.rev && !item.closed) {
    if (clean(item.chat)) state = (await look(item.chat).catch(() => null))?.state
    detail.session = state === 'closed' && item.resume ? '会话已关，可以回到会话接着办'
      : !item.chat && item.reopened ? '会话已在终端里续开' : states.get(state) || '会话状态无法确认，请人工核对'
    detail.working = state === 'working'
    detail.attention = ['closed', 'blocked', 'waiting', 'done'].includes(state)
    detail.document += '\n    ' + detail.session + '\n'
  }
  if (op === 'work-detail') return detail
  if (op !== 'work-reclaim' || input.confirm !== true || input.stopped !== true || !workId.startsWith('job:') ||
      !item.rev || item.closed || item.rev !== input.rev || !item.stamp || item.stamp !== input.seen ||
      typeof input.evidence !== 'string' || !input.evidence.trim() || input.evidence.length > 360 || signal?.aborted) {
    throw new Error('委托已变化或缺少核对依据，请重新查看交接单。')
  }
  if (detail.working) throw new Error('原会话还在工作，请先核实并妥善停下。')
  await verify()
  if (signal?.aborted) throw new Error('已取消接回。')
  await execute({ op, workId, rev: item.rev, seen: item.stamp, confirm: true, evidence: input.evidence.trim() })
  return { message: '本人已接回。原任务和原单保持不变。' }
}

export async function launchOnce({ booking, free, execute, verify, start }) {
  let launched, checking = false, checked = false, attempted = false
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
    if (checking) throw Object.assign(new Error('本次未取得启动确认，请核对「进行中」和原会话，勿重复交办。'), { unsure: true })
    const unknown = attempted && !error.notStarted
    if (unknown) error.unsure = true
    try {
      if (booking) await send(unknown ? 'unknown' : 'refused', error.locator)
      else if (unknown && free) await execute({ op: 'work-unknown', locator: error.locator })
    } catch {
      throw Object.assign(new Error((unknown ? '启动结果不明' : '本次未启动') + '，回执没登记。请核实原会话和「进行中」，勿重复交办。'), { unsure: true })
    }
    if (unknown && (booking || free)) {
      throw Object.assign(new Error('启动结果待核，请在「进行中」查看交接单，先查原会话，勿重复交办。'), { unsure: true })
    }
    throw error
  }
  if (booking) {
    try {
      await send('sent', { chat: clean(launched.chat), terminal: clean(launched.terminal), operation: clean(launched.operation) })
    } catch {
      throw Object.assign(new Error('已启动，回执没登记。请核实原会话和「进行中」，勿重新交办。'), { unsure: true })
    }
  }
  return launched.chat
}
