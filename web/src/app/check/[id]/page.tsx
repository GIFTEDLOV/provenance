import { CheckClient } from "./client";

export default async function CheckPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <CheckClient id={id} />;
}
