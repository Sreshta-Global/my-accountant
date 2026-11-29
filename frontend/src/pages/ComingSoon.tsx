import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'

export function ComingSoon({ title, phase, text }: { title: string; phase: string; text: string }) {
  return (
    <div className="mx-auto max-w-xl pt-10">
      <Card>
        <CardContent className="space-y-2 p-6">
          <div className="flex items-center gap-2">
            <h1 className="text-lg font-semibold">{title}</h1>
            <Badge tone="info">{phase}</Badge>
          </div>
          <p className="text-sm text-muted-foreground">{text}</p>
        </CardContent>
      </Card>
    </div>
  )
}
