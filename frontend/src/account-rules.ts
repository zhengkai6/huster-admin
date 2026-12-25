export const usernameRule = '用户名须为 3–64 位，仅限小写英文字母、数字、下划线、点或连字符。'
export const passwordRule = '密码须为 12–128 个字符，至少包含 5 种不同字符，且不能是常见口令。'
export const validUsername = (s: string) => s.length >= 3 && s.length <= 64 && !/[^a-z0-9_.-]/.test(s)

const common = new Set(['password1234', 'password12345', 'administrator', '123456789012', 'qwertyuiop123'])
// Non-ASCII case folds that can occur in these ASCII denylist entries.
const fold: Record<string, string> = { 'ß': 'ss', 'ſ': 's', 'ﬅ': 'st', 'ﬆ': 'st' }
export function validPassword(value: string) {
  const chars = Array.from(value)
  return chars.length >= 12 && chars.length <= 128 && new Set(chars).size >= 5 &&
    !common.has(value.toLowerCase().replace(/[ßſﬅﬆ]/g, c => fold[c]))
}
