"use client"

// The workspace's home: one composer, and the daemon's status beneath it.
// It follows the CLI's shape (input box -> answer) rather than a marketing
// hero: the first thing a person does here is type.

import * as React from "react"
import { useRouter } from "next/navigation"
import { ArrowUp, Command } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"


const HINTS = [
  ["/model", "switch model"],
  ["/agents", "spawn a subagent"],
  ["/tools", "what it can do"],
  ["? ", "every key"],
] as const

export default function DashboardPage() {
  const router = useRouter()
  const [draft, setDraft] = React.useState("")
  const focus = React.useRef<HTMLTextAreaElement>(null)

  React.useEffect(() => {
    focus.current?.focus()
  }, [])

  const send = () => {
    const text = draft.trim()
    if (!text) return
    router.push(`/dashboard/chat?q=${encodeURIComponent(text)}`)
  }

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-2xl flex-col items-center justify-center gap-8">
      <div className="text-center">
        <h1 className="font-display text-3xl font-semibold tracking-tight">JEBAT</h1>
        <p className="mt-2 text-sm text-muted-foreground">your agents, your machines, your rules</p>
      </div>

      <div className="w-full rounded-lg border border-border bg-card focus-within:border-primary/60">
        <Textarea
          ref={focus}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault()
              send()
            }
          }}
          placeholder="Ask, or type / for a command…"
          aria-label="Message JEBAT"
          rows={3}
          className="resize-none border-0 bg-transparent focus-visible:ring-0"
        />
        <div className="flex items-center justify-between border-t border-border px-2 py-1.5">
          <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
            {HINTS.map(([key, what]) => (
              <span key={key} className="hidden items-center gap-1 sm:flex">
                <kbd className="rounded border border-border px-1 font-mono text-[10px]">{key}</kbd>
                {what}
              </span>
            ))}
          </div>
          <Button size="sm" onClick={send} disabled={!draft.trim()} aria-label="Send">
            <ArrowUp className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <p className="flex items-center gap-1 text-xs text-muted-foreground">
        <Command className="h-3 w-3" aria-hidden="true" /> K for everything
      </p>
    </div>
  )
}
