/** Presentation flags only — never change backend semantics. */

export function isShellV2Enabled(): boolean {
  return process.env.NEXT_PUBLIC_UI_SHELL_V2 === "true";
}
