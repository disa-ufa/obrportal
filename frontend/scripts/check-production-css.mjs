import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import postcss from 'postcss';

export function checkProductionCss(css) {
  const root = postcss.parse(css);
  const required = new Map([['.flex', ['display', 'flex']], ['.grid', ['display', 'grid']], ['.hidden', ['display', 'none']], ['.p-6', ['padding', '1.5rem']]]);
  root.walkAtRules('tailwind', () => { throw new Error('Unprocessed Tailwind directive'); });
  root.walkRules(rule => {
    for (const selector of rule.selectors) {
      const value = required.get(selector);
      if (value && rule.nodes.some(n => n.type === 'decl' && n.prop === value[0] && n.value === value[1])) required.delete(selector);
    }
  });
  let responsive = false;
  root.walkAtRules('media', media => {
    if (!/(?:min-width:\s*1024px|width\s*>=\s*1024px)/.test(media.params)) return;
    media.walkRules(rule => {
      if (rule.selectors.includes('.lg\\:flex') && rule.nodes.some(n => n.prop === 'display' && n.value === 'flex')) responsive = true;
    });
  });
  if (required.size || !responsive) throw new Error(`Incomplete production utility CSS: ${[...required.keys()].join(', ')}; responsive=${responsive}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const dist = process.argv[2] || fileURLToPath(new URL('../dist', import.meta.url));
  const files = (await fs.readdir(path.join(dist, 'assets'))).filter(n => n.endsWith('.css'));
  if (!files.length) throw new Error('No production CSS assets');
  checkProductionCss((await Promise.all(files.map(n => fs.readFile(path.join(dist, 'assets', n), 'utf8')))).join('\n'));
  console.log('PRODUCTION_CSS_UTILITY_GATE=PASS');
}
