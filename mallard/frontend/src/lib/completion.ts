import type { ArgSpec, Catalog, CommandDef, PlayerRef } from './types';

export interface Token {
  raw: string;
  value: string;
  rawStart: number;
  rawEnd: number;
  valueStart: number;
  valueEnd: number;
  quote: '"' | "'" | null;
}

export interface Suggestion {
  value: string;
  label: string;
  detail: string;
  source: string;
  kind: 'command' | 'value';
  rank: number;
  summary?: string;
}

export interface CompletionResult {
  suggestions: Suggestion[];
  activeArg: ArgSpec | null;
  command: CommandDef | null;
  replaceStart: number;
  replaceEnd: number;
  tokenIndex: number;
  quoted: boolean;
  prefix: string;
  hint: string;
  validation: { level: 'ok' | 'info' | 'warn' | 'error'; text: string } | null;
}

export function tokenize(line: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  while (i < line.length) {
    while (i < line.length && /\s/.test(line[i])) i++;
    if (i >= line.length) break;
    const rawStart = i;
    let quote: '"' | "'" | null = null;
    let value = '';
    let valueStart = i;
    let valueEnd = i;
    if (line[i] === '"' || line[i] === "'") {
      quote = line[i] as '"' | "'";
      i++;
      valueStart = i;
      while (i < line.length && line[i] !== quote) {
        value += line[i++];
      }
      valueEnd = i;
      if (line[i] === quote) i++;
      // allow trailing characters adjacent to a closing quote
      while (i < line.length && !/\s/.test(line[i])) {
        value += line[i++];
      }
    } else {
      valueStart = i;
      while (i < line.length && !/\s/.test(line[i])) {
        if (line[i] === '"' || line[i] === "'") {
          const q = line[i] as '"' | "'";
          i++;
          while (i < line.length && line[i] !== q) value += line[i++];
          if (line[i] === q) i++;
        } else {
          value += line[i++];
        }
      }
      valueEnd = i;
    }
    tokens.push({
      raw: line.slice(rawStart, i),
      value,
      rawStart,
      rawEnd: i,
      valueStart,
      valueEnd: quote ? valueEnd : i,
      quote
    });
  }
  return tokens;
}

function currentToken(line: string, cursor: number): { token: Token | null; index: number } {
  const tokens = tokenize(line);
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (cursor >= t.rawStart && cursor <= t.rawEnd) {
      // If cursor sits exactly after a closed quote, keep editing the same token.
      return { token: t, index: i };
    }
  }
  return { token: null, index: tokens.length };
}

function fuzzyScore(candidate: string, query: string): number | null {
  const c = candidate.toLowerCase();
  const q = query.toLowerCase();
  if (!q) return 3;
  if (c === q) return 0;
  if (c.startsWith(q)) return 1;
  const idx = c.indexOf(q);
  if (idx > 0) return 2.5;
  let pos = 0;
  let gaps = 0;
  let last = -1;
  for (const ch of q) {
    const found = c.indexOf(ch, pos);
    if (found === -1) return null;
    if (last !== -1 && found !== last + 1) gaps++;
    last = found;
    pos = found + 1;
  }
  return 3 + gaps * 0.1 + (last > 8 ? 0.2 : 0);
}

function conditionMatches(spec: ArgSpec, priorValues: string[]): boolean {
  if (!spec.when) return true;
  const [key, allowed] = spec.when.split(':');
  if (!allowed) return true;
  const tokenIdx = Number(key.replace(/[^0-9]/g, ''));
  const actual = priorValues[Number.isFinite(tokenIdx) ? tokenIdx : priorValues.length - 1] ?? '';
  // `when` uses "action:add,remove": resolve the argument named "action"
  if (key.startsWith('action')) {
    const actionIdx = priorValues.findIndex((v) => allowed.split(',').includes(v.toLowerCase()));
    if (priorValues.length >= 1 && actionIdx >= 0) return true;
    return false;
  }
  return allowed.split(',').includes(actual.toLowerCase());
}

export function buildCompletion(
  line: string,
  cursor: number,
  catalog: Catalog,
  players: PlayerRef[],
  recent: string[],
  opts: { offline: boolean; bridgeAvailable: boolean }
): CompletionResult {
  const tokens = tokenize(line);
  const cur = currentToken(line, cursor);
  const token = cur.token;
  const tokenIndex = cur.index;
  const replaceStart = token ? token.valueStart : cursor;
  const replaceEnd = token ? token.valueEnd : cursor;
  const quoted = Boolean(token?.quote);
  let valueCursor = cursor;
  if (token) {
    if (cursor < token.valueStart) valueCursor = token.valueStart;
    else if (cursor > token.valueEnd) valueCursor = token.valueEnd;
  }
  const prefix = token ? token.value.slice(0, Math.max(0, valueCursor - token.valueStart)) : '';
  const priorTokens = tokens.slice(0, tokenIndex);
  const priorValues = priorTokens.map((t) => t.value);
  const commandName = priorValues[0]?.toLowerCase().replace(/^minecraft:/, '') ?? '';

  let command: CommandDef | null = null;
  let activeArg: ArgSpec | null = null;
  let candidates: { value: string; detail: string; source: string }[] = [];
  let hint = '';
  let validation: CompletionResult['validation'] = null;
  let suggestions: Suggestion[] = [];

  if (tokenIndex === 0) {
    const query = prefix.toLowerCase();
    // Keep an empty input quiet: Up/Down should browse history immediately
    // instead of opening the command list on every focus or after submit.
    if (!line.trim()) {
      return {
        suggestions: [],
        activeArg: null,
        command: null,
        replaceStart: replaceStart,
        replaceEnd: replaceEnd,
        tokenIndex,
        quoted,
        prefix,
        hint: '',
        validation: null
      };
    }
    suggestions = catalog.commands
      .map((cmd) => {
        const score = fuzzyScore(cmd.name, query);
        if (score === null) return null;
        const recentIdx = recent.indexOf(cmd.name);
        const adjusted = score + (recentIdx >= 0 ? -0.02 * Math.min(recentIdx, 5) : 0);
        const suggestion: Suggestion = {
          value: cmd.name,
          label: cmd.name,
          detail: cmd.syntax,
          source: cmd.source,
          kind: 'command',
          rank: adjusted,
          summary: cmd.summary
        };
        return suggestion;
      })
      .filter((s): s is Suggestion => s !== null)
      .sort((a, b) => a.rank - b.rank || a.label.localeCompare(b.label))
      .slice(0, 12);
    if (prefix) {
      hint = 'Commands · local index';
    }
  } else {
    command = catalog.commands.find((c) => c.name === commandName) ?? null;
    if (!command) {
      const typed = priorValues[0];
      validation = {
        level: 'info',
        text: typed
          ? `“${typed}” is not in the local ${catalog.edition === 'paper' ? 'Paper/vanilla' : 'vanilla'} index. It will still be sent as typed.`
          : ''
      };
      suggestions = [];
    } else {
      const argIndex = tokenIndex - 1;
      const priorArgValues = priorValues.slice(1);
      activeArg = command.args[argIndex] ?? null;
      if (activeArg && conditionMatches(activeArg, priorArgValues)) {
        const spec = activeArg;
        const values: { value: string; detail: string; source?: string }[] = [];
        if (spec.kind === 'literal' || spec.kind === 'enum' || spec.kind === 'gamerule') {
          for (const v of spec.values ?? []) values.push({ value: v, detail: spec.hint ?? spec.name });
        } else if (spec.kind === 'players') {
          for (const p of players) values.push({ value: p.name, detail: 'Online player · ping sample' });
          const selectors = [
            ['@a', 'All players'],
            ['@p', 'Nearest player'],
            ['@r', 'Random player'],
            ['@s', 'Server / executing entity']
          ];
          for (const [v, detail] of selectors) values.push({ value: v, detail: `Selector · ${detail}` });
        } else if (spec.kind === 'number') {
          for (const v of spec.values ?? []) values.push({ value: v, detail: spec.name });
        }
        const query = prefix.toLowerCase();
        suggestions = values
          .map((cand) => {
            const score = fuzzyScore(cand.value, query);
            if (score === null) return null;
            const recentKey = `${commandName}:${argIndex}:${cand.value}`;
            const rIdx = recent.indexOf(recentKey);
            const adjusted = score + (rIdx >= 0 ? -0.02 * Math.min(rIdx, 5) : 0);
            const suggestion: Suggestion = {
              value: cand.value,
              label: cand.value,
              detail: cand.detail,
              source: spec.kind === 'players' && cand.value.startsWith('@') ? 'selector' : 'local-index',
              kind: 'value',
              rank: adjusted,
              summary: `${spec.name}${spec.required ? ' · required' : ''}`
            };
            return suggestion;
          })
          .filter((s): s is Suggestion => s !== null)
          .sort((a, b) => a.rank - b.rank || a.label.localeCompare(b.label))
          .slice(0, 12);
        hint = `${command.name} · <${spec.name}>${spec.required ? ' required' : ' optional'}${players.length === 0 && spec.kind === 'players' ? ' · no player names in the latest sample' : ''}`;
        if (tokenIndex === 0 && !catalog.commands.some((c) => c.name.startsWith(query))) {
          hint = '';
        }
      } else if (activeArg && !conditionMatches(activeArg, priorArgValues)) {
        hint = `${command.name} · no argument at this position`;
      } else {
        hint = `${command.name} · all arguments supplied`;
      }

      const completed = priorValues.slice(1).length;
      const required = command.args.filter((a) => a.required).length;
      if (completed < required) {
        const missing = command.args.slice(completed).find((a) => a.required);
        validation = {
          level: 'info',
          text: `Needs <${missing?.name ?? 'argument'}> · ${command.syntax}`
        };
      }
      if (opts.offline) {
        validation = { level: 'warn', text: 'Server offline — sending is disabled until it reconnects.' };
      }
    }
  }

  if (!token && line.length > 0 && !/\s$/.test(line) && tokenIndex === 0) {
    // cursor at line end without whitespace is handled above by rawEnd >= cursor for last token
  }

  if (opts.bridgeAvailable) {
    hint = hint ? `${hint} · bridge mode` : hint;
  }
  return {
    suggestions,
    activeArg,
    command,
    replaceStart,
    replaceEnd,
    tokenIndex,
    quoted,
    prefix,
    hint,
    validation
  };
}

export function applySuggestion(
  line: string,
  cursor: number,
  result: CompletionResult,
  suggestion: Suggestion
): { line: string; cursor: number } {
  const raw = suggestion.value;
  let insertion = raw;
  if (!result.quoted && /\s/.test(raw)) {
    insertion = `"${raw}"`;
  }
  const before = line.slice(0, result.replaceStart);
  const after = line.slice(result.replaceEnd);
  const atEnd = result.replaceEnd >= line.length || /^\s/.test(after);
  let needsSpace = true;
  if (result.tokenIndex >= 1) {
    const cmd = result.command;
    const argIdx = result.tokenIndex - 1;
    if (cmd && argIdx >= cmd.args.length - 1 && result.activeArg && !result.activeArg.required) {
      needsSpace = true;
    }
  }
  if (!atEnd) needsSpace = false;
  const trailing = needsSpace && !/^\s/.test(after) && after.length === 0 ? ' ' : '';
  const nextLine = before + insertion + trailing + after;
  const nextCursor = before.length + insertion.length + trailing.length;
  return { line: nextLine, cursor: nextCursor };
}

export interface HighlightSegment {
  text: string;
  cls: string;
}

export function highlightLine(line: string, catalog: Catalog, commandName?: string): HighlightSegment[] {
  if (!line) return [];
  const segments: HighlightSegment[] = [];
  const tokens = tokenize(line);
  let pos = 0;
  const command = commandName
    ? catalog.commands.find((c) => c.name === commandName.toLowerCase())
    : undefined;
  tokens.forEach((token, idx) => {
    if (token.rawStart > pos) segments.push({ text: line.slice(pos, token.rawStart), cls: '' });
    let cls = '';
    const val = token.value;
    if (idx === 0) {
      const name = val.replace(/^minecraft:/, '').toLowerCase();
      cls = catalog.commands.some((c) => c.name === name) ? 'hl-cmd' : 'hl-unknown';
    } else if (token.quote) {
      cls = 'hl-string';
    } else if (val.startsWith('@')) {
      cls = 'hl-selector';
    } else if (/^-?\d+(\.\d+)?$/.test(val)) {
      cls = 'hl-number';
    } else if (command && /^(true|false)$/i.test(val)) {
      cls = 'hl-literal';
    } else {
      const arg = command?.args[idx - 1];
      if (arg && (arg.kind === 'literal' || arg.kind === 'enum' || arg.kind === 'gamerule')) {
        cls = (arg.values ?? []).some((v) => v.toLowerCase() === val.toLowerCase())
          ? 'hl-literal'
          : 'hl-arg';
      } else if (idx === 1) {
        cls = 'hl-arg';
      } else {
        cls = 'hl-arg';
      }
    }
    segments.push({ text: token.raw, cls });
    pos = token.rawEnd;
  });
  if (pos < line.length) segments.push({ text: line.slice(pos), cls: '' });
  return segments;
}

export function splitCommand(line: string): { name: string; args: string[] } {
  const tokens = tokenize(line);
  return {
    name: tokens[0]?.value.replace(/^minecraft:/, '').toLowerCase() ?? '',
    args: tokens.slice(1).map((t) => t.value)
  };
}
