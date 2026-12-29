// The unattended switch. A shift is an ordinary Hive chat that has opened one with `wf night begin`,
// so turning it on opens that chat, and turning it off ends the shift in the engine at once.
const startKey = 'shiftStart'
const patience = 6 * 60e3 // How long a chat may take to open its shift before the strip says it did not.
const settling = 30e3 // A new chat may not count as working until its first turn has begun.

/** `launch(project)` settles the person's default tool and returns what opens it with the given words.
 * `look(chat)` says how that chat is doing: working, waiting, blocked, done or closed, and its last words. */
export function shifts({ storage, current, execute, launch, look, clock = Date.now }) {
  let changing = false

  async function remember(project, value) {
    await storage.set(startKey, { ...await storage.get(startKey), [project.path]: value })
  }

  // What the engine says, plus how the chat opened from here is doing. Being asked for is not being on:
  // a chat that stopped before it opened its shift must show up while the person is still looking.
  async function view(project, { duty }) {
    if (!duty) return { duty }
    let mine = (await storage.get(startKey))?.[project.path]
    const opened = mine ? Date.parse(duty.began) - mine.at : -1
    if (opened >= 0 && (!duty.active || opened > 5 * patience)) mine = undefined // It has ended since, or this shift is another chat's.
    const chat = mine?.chat ? await look(mine.chat) : { state: '', said: '' }
    const waited = mine ? clock() - mine.at : 0
    const stopped = ['waiting', 'blocked', 'done', 'closed'].includes(chat.state) && waited > settling
    return { duty: { ...duty, version: project.version, working: chat.state === 'working',
      starting: Boolean(mine && !duty.active && !stopped && waited < patience),
      stuck: mine && !duty.active && (stopped || waited >= patience) ? chat.state || 'slow' : '',
      asks: Boolean(duty.active && ['waiting', 'blocked'].includes(chat.state)), said: chat.said } }
  }

  async function handle(input) {
    const { op } = input
    const project = await current(input.id, input.key)
    const run = args => execute(project, { op, ...args })
    if (op === 'duty') return view(project, await run())
    if (input.confirm !== true || !['duty-level', 'duty-every', 'duty-end', 'duty-begin'].includes(op)) throw new Error('页面已过期，请刷新后再操作。')
    if (op === 'duty-level') return view(project, await run({ level: input.level }))
    if (op === 'duty-every') return view(project, await run({ every: input.every }))
    if (op === 'duty-end') {
      const reply = await run()
      await remember(project, null)
      return view(project, reply)
    }
    const { duty } = await view(project, await run({ op: 'duty' }))
    if (duty?.starting) throw new Error('正在开班，请稍候。')
    const { prompt } = await run()
    const open = await launch(project)
    // Written first: when the outcome is unknown, a second click must not open a second chat.
    const mine = { at: clock() }
    await remember(project, mine)
    const { agent, chat } = await open(prompt).catch(async error => {
      // Only a definite refusal rules out an already running chat or terminal.
      if (error.notStarted) await remember(project, null)
      throw error
    })
    if (chat) await remember(project, { ...mine, chat })
    return { ...await view(project, await run({ op: 'duty' })), agent }
  }

  return async input => {
    const reads = input.op === 'duty'
    if (changing && !reads) return { ok: false, error: '正在处理上一项，请稍候。' }
    if (!reads) changing = true
    try {
      return { ok: true, ...await handle(input) }
    } catch (error) {
      return { ok: false, error: String(error.message).slice(0, 340) }
    } finally {
      if (!reads) changing = false
    }
  }
}
