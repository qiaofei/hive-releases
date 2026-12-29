// Trusted worker only. All executable paths come from the approved plugin installation.
// The frame supplies workspace IDs and confirmations, never a release or a command.
import { lstat, readFile } from 'node:fs/promises'
import { join } from 'node:path'

const noPython = '需要 Python 3.11 或更新版本。安装后请重启 Orca 再检测。'
const noGit = '没有找到 Git，请安装后重新打开本机项目。'
const noPackage = '未能核对 Hive 运行包，请从模板仓根目录安装并重新检测。'
export const policy = 'workflow/hive-runtime.toml'

export async function exists(file) {
  try { await lstat(file); return true }
  catch (error) { if (error.code === 'ENOENT') return false; throw error }
}

export async function machine(exec) {
  const [python, git] = await Promise.all([
    exec('python3', ['-IB', '-c', 'import sys; sys.exit(sys.version_info < (3,11))'], { timeout: 5000 }),
    exec('git', ['--version'], { timeout: 5000 })
  ])
  const issues = []
  if (!python.ok) issues.push(noPython)
  if (!git.ok) issues.push(noGit)
  return issues
}

export function runtimes({ home, exec, origin }) {
  const binary = join(home, 'pilot/hive-cli/hive_runtime.py')
  let setup, info

  async function source() {
    if (!info) info = origin().catch(() => ({ kind: 'unknown', channel: 'local' }))
    return info
  }

  async function admin(cwd, ...args) {
    const response = await exec('python3', ['-IB', binary, ...args], { cwd, timeout: 35000 })
    let value
    try { value = JSON.parse(response.out) } catch {}
    if (!response.ok || !value?.ok) {
      throw new Error(value?.error || (await machine(exec))[0] || noPackage)
    }
    return value
  }

  async function prepare(retry = false) {
    if (!setup || retry) setup = (async () => {
      const { channel = 'stable' } = await source()
      const result = await admin(home, 'prepare', '--channel', channel)
      if (!result.active) throw new Error('本机使用其他 Hive 渠道。请核对正在使用的安装来源。')
      return { result }
    })().catch(error => ({ error: error.message }))
    return setup
  }

  async function resolve(path) {
    const { error } = await prepare()
    try {
      const result = await admin(path, 'resolve')
      return { ...result, ...(error && { warning: error }) }
    } catch (missing) {
      return { error: error || missing.message }
    }
  }

  async function session(project, name) {
    if (!project.managed) return ''
    const response = await admin(project.path, 'session', project.runtime.id, ...(name ? [name] : []))
    if (!/^[a-f0-9]{32}$/.test(response.context)) throw new Error(noPackage)
    const read = 'workflow/engine/wf context read ' + response.context
    const run = 'workflow/engine/wf context run ' + response.context
    return '\n\n本次 Hive 委托编号 ' + response.context + '，引擎 ' + response.engine +
      '。从发起工作区执行 ' + read + ' skills/hive/SKILL.md。' +
      '所有岗位卡和附件按本次版本读取，例如 ' + read + ' cards/assistant.md。' +
      '本轮 wf 和内置工具均用 ' + run + ' wf <参数> 或 ' + run + ' role_skills.py <卡名> 等入口。' +
      '按需传递同一编号。编号只固定程序版本，不增加授权。'
  }

  async function report(project, retry) {
    const install = await source()
    let bundled
    try { bundled = (await readFile(join(home, 'VERSION'), 'utf8')).trim() } catch {}
    if (!project.managed) return { install, bundled }
    const { error } = await prepare(retry)
    try {
      const value = await admin(project.path, 'project', 'status')
      return { install, bundled, ...value, ...(error && { warning: error }) }
    } catch (failure) { return { install, bundled, error: error || failure.message } }
  }

  return { admin, prepare, resolve, session, report, source }
}
