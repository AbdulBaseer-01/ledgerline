// Every page renders real data without console errors, error states or horizontal overflow
// at desktop, tablet and phone widths.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const pages = ['/', '/inventory', '/products', '/products/1', '/purchase-orders', '/suppliers', '/forecasting',
    '/replenishment', '/analytics', '/models', '/models?tab=compare', '/models?tab=original', '/models?tab=versions',
    '/super-model', '/intelligence/seasonal', '/intelligence/trend', '/intelligence/product', '/intelligence/product?product=1',
    '/datasets', '/settings', '/settings?tab=replenishment', '/settings?tab=categories',
    '/settings?tab=locations'];
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(`${page.url()}: ${m.text()}`); });
  page.on('pageerror', e => errors.push(`${page.url()}: ${e.message}`));
  for (const [w, h] of [[1440, 900], [820, 1180], [390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    for (const p of pages) {
      await page.goto('__BASE__' + p);
      await page.waitForLoadState('networkidle');
      await page.locator('h1').first().waitFor();
      const failed = await page.getByText('Could not load this data').count();
      expect(failed === 0, `${p} at ${w}px shows an error state`);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
      expect(!overflow, `${p} overflows horizontally at ${w}px`);
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  expect(errors.length === 0, 'console errors:\n' + errors.join('\n'));
  return `${pages.length} pages x 3 widths`;
}
