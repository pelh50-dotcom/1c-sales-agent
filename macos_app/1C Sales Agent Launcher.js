function run() {
  const app = Application.currentApplication();
  app.includeStandardAdditions = true;
  const command = "/Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/.venv/bin/python /Users/viktorpelyh/Documents/Codex/2026-04-22-files-mentioned-by-the-user-landing/macos_app/launch_1c_agent.py";
  return app.doShellScript(command);
}
