"""Session-local recommendations from the installed skill index, never attached file text."""
from __future__ import annotations

import re
from pathlib import Path

_RULES = {
    'laravel': r'laravel|eloquent|artisan|blade',
    'ui-ux': r'ui[ /-]?ux|redesign|dashboard|mobile layout|user interface|accessibility',
    'web-developer': r'frontend|responsive|css|react|vue|html|mobile dashboard',
    'database': r'sql|postgres(?:ql)?|sqlite|database|query plan|queries|schema migration',
    'cybersecurity': r'security review|hardening|review security|secure defaults',
    'jebat-harness': r'jebat harness|pencak|pencak harness|governed autonomy|evidence gate|audit trail',
    'jebat-memory': r'auto[- ]?mimpi|self[- ]?learn|dream consolidation|memory system|forgetting curve|learning profile|knowledge base|consolidate memory',
    'jebat-wiki': r'jebat wiki|wiki search|wiki lint|wiki page|project documentation|knowledge base|rag retrieval|full.text search',
}


class AutoSkills:
    def __init__(self):
        self.mode = 'on'
        self.automatic = set()
        self.stack = []
        for marker, label in (('artisan', 'Laravel'), ('pyproject.toml', 'Python'), ('package.json', 'Node'),
                              ('Cargo.toml', 'Rust'), ('go.mod', 'Go'), ('composer.json', 'PHP')):
            if Path(marker).is_file():
                self.stack.append(label)
        self.reasons = {}
        self.excluded = set()

    def removed(self, name):
        self.automatic.discard(name)
        self.excluded.add(name)
        self.reasons.pop(name, None)

    def manual(self, name):
        self.automatic.discard(name)
        self.excluded.discard(name)
        self.reasons[name] = 'selected manually'

    def why(self, active):
        return '\n'.join(f"{name}: {self.reasons.get(name, 'selected at launch')}" for name in active) or 'No skills loaded.'

    @staticmethod
    def _trusted(skills, name):
        # Front matter can override metadata, so validate the actual resolved file.
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', name):
            return False
        path, source = skills._find_skill(name)
        if not path or path.is_symlink() or not path.is_file():
            return False
        roots = (skills.skills_dir,) if source == 'installed' else (
            skills._WORKSPACE_DIR / 'skills', skills._WORKSPACE_DIR / 'jebat-tokguru' / 'skills')
        return any(not root.is_symlink() and path.resolve().is_relative_to(root.resolve()) for root in roots)

    def preview(self, prompt, agent, skills):
        from copy import copy
        from types import SimpleNamespace
        if self.mode == 'off' or not prompt.strip():
            return []
        selection = copy(self)
        selection.automatic = self.automatic.copy()
        selection.reasons = self.reasons.copy()
        trial = SimpleNamespace(active_skill_names=list(agent.active_skill_names))
        return selection.apply(prompt, trial, skills, lambda _: True)

    def apply(self, prompt, agent, skills, confirm):
        if not skills or not prompt:
            return []
        text = prompt.casefold()
        if self.mode == 'off':
            self.release(agent)
            return []
        if re.search(r"\b(?:do not|don't|no|without|skip) (?:auto[- ]?)?(?:load(?:ing)? )?skills?\b", text):
            self.release(agent)
            return []
        matches = []
        for name, _ in skills.list_skills():
            if name in self.excluded or (name in agent.active_skill_names and name not in self.automatic):
                continue
            if name not in _RULES and not re.search(r'\b(?:use|load|apply)\s+(?:the\s+)?' + re.escape(name.lower()) + r'\b', text):
                continue
            pattern = _RULES.get(name, re.escape(name.lower()))
            match = re.search(r'(?<![\w-])(?:' + pattern + r')(?![\w-])', text)
            reason = f'matched “{match[0]}”' if match else ''
            if name == 'laravel' and not reason and re.search(r'\b(route|controller|migration|auth|login)\b', text) and 'Laravel' in self.stack:
                reason = 'Laravel project (artisan) and a backend task'
            if name == 'web-developer' and not reason and 'Node' in self.stack and re.search(r'\b(component|stylesheet|navbar|browser)\b', text):
                reason = 'Node project (package.json) and a browser task'
            if reason and self._trusted(skills, name):
                matches.append((match.start() if match else len(text), name, reason))
        if matches or not re.match(r'^(?:continue|next|yes|go ahead|do it|keep going|try again)\b', text):
            self.release(agent, {name for _, name, _ in matches})
        chosen = []
        for _, name, reason in sorted(matches):
            if name in self.automatic:
                continue
            trial = [*agent.active_skill_names, *(n for n, _ in chosen), name]
            body = next((body for n, body in skills.context_skills(trial) if n == name), None)
            if body is not None:
                chosen.append((name, f'{reason} · ~{(len(body) + 3) // 4:,} tokens'))
            if len(chosen) == 2:
                break
        if chosen and self.mode == 'ask' and not confirm('Load skills?\n' + '\n'.join(f'{n}: {r}' for n, r in chosen)):
            return []
        self.reasons.update(chosen)
        self.automatic.update(n for n, _ in chosen)
        agent.active_skill_names.extend(n for n, _ in chosen)
        return chosen

    def release(self, agent, keep=()):
        for name in self.automatic.difference(keep):
            if name in agent.active_skill_names:
                agent.active_skill_names.remove(name)
            self.automatic.discard(name)
            self.reasons.pop(name, None)
