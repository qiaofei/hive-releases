// Unsubmitted notes live only in this panel, like the other unfinished forms.
// Never reserve an original or pass a saved policy, approval or source body to the worker.
window.hiveDrafts = state => {
  const prefix = 'hive-cli.work-notes.v1:'
  const key = () => {
    const p = state.project
    return prefix + JSON.stringify([p.repo, p.branch, p.path, state.board.scope])
  }
  const read = k => {
    const items = JSON.parse(localStorage.getItem(k) || '[]')
    if (!Array.isArray(items) || !items.every(d => d && /^[a-f0-9]{32}$/.test(d.id) &&
      typeof d.revision === 'string' && typeof d.spec?.goal === 'string')) throw new Error('草稿格式有误。')
    return items
  }
  const list = () => {
    if (!state.board || !state.project) return []
    try { return read(key()) } catch { return [] }
  }
  const identity = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
  function open(draft) {
    const k = key()
    const id = draft?.id || identity()
    const current = () => {
      if (k !== key()) throw new Error('项目或飞书身份已变化，请重新打开草稿。')
      const items = read(k)
      if (items.find(d => d.id === id)?.revision !== draft?.revision) throw new Error('草稿已在别处修改，请重新打开。')
      return items.filter(d => d.id !== id)
    }
    const save = async data => {
      const commit = () => {
        const items = current()
        if (data) items.unshift({ ...data, id, updated: new Date().toISOString(), revision: identity() })
        try { localStorage.setItem(k, JSON.stringify(items)) }
        catch { throw new Error('本地存储不可用，请先复制保留填写内容。') }
      }
      if (navigator.locks) await navigator.locks.request(k, commit)
      else commit()
    }
    return { id, current, save }
  }
  /** What he said of the gaps in one Work: those he let go and answers not sent yet. Each gap in full, as two can begin alike. */
  const aside = 'hive-cli.gaps.v1:'
  function onGaps(work) {
    const k = aside + JSON.stringify([state.project.repo, work])
    let kept
    try { kept = JSON.parse(localStorage.getItem(k)) } catch { /* It starts empty. */ }
    const off = new Set(Array.isArray(kept?.off) ? kept.off : []), words = new Map(Array.isArray(kept?.words) ? kept.words : [])
    const keep = () => {
      try { off.size || words.size ? localStorage.setItem(k, JSON.stringify({ off: [...off], words: [...words] })) : localStorage.removeItem(k) }
      catch { /* Without storage it lasts as long as the card. */ }
    }
    return { off, words, keep, clear: () => { off.clear(); words.clear(); keep() } }
  }
  function forget(repo) {
    const own = '[' + JSON.stringify(repo) + ','
    for (const k of Object.keys(localStorage)) if (k.startsWith(prefix + own) || k.startsWith(aside + own)) localStorage.removeItem(k)
  }
  return { list, open, onGaps, forget }
}
