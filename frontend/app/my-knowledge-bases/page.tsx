import { redirect } from "next/navigation";

export default function MyKnowledgeBasesPage() {
  redirect("/knowledge-bases?filter=mine");
}
