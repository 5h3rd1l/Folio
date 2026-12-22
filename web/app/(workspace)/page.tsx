import { redirect } from "next/navigation";

// Match the root redirect in next.config.js when routing falls back to this page.
export default function WorkspaceRootPage() {
  redirect("/chat");
}
