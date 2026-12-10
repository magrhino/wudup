/** How to leave read-only mode. `action` completes "To …", such as "apply updates". */
export function enableChangesHint(action: string): string {
  return `To ${action}, set WUD_WEB_MUTATIONS_ENABLED=true in .env and run docker compose up -d.`;
}

export function readOnlyMessage(action: string): string {
  return `Read-only mode is active. ${enableChangesHint(action)}`;
}
