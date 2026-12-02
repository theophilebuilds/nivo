import { Badge } from "@/components/ui/badge";

export function SampleBadge({ sample }: { sample?: boolean }) {
  if (!sample) return null;
  return <Badge variant="outline">Sample data</Badge>;
}
