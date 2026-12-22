import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

test("Folio has no software update checks in the sidebar or settings", () => {
  for (const file of [
    "components/sidebar/WorkspaceMenu.tsx",
    "features/ui-layout/classic/ClassicSidebarShell.tsx",
    "lib/settings-extensions.ts",
    "features/settings/sections/AboutSettingsSection.tsx",
  ]) {
    assert.doesNotMatch(readFileSync(file, "utf8"), /VersionBadge|app-update|system\/update|update-checks/);
  }
});
