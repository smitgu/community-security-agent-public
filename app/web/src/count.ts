/** A count with its noun, one or several: "1 file", "2 files" ("1 dependency", "3 dependencies" with ``several``). */
export const count = (n: number, one: string, several = `${one}s`) => `${n} ${n === 1 ? one : several}`
