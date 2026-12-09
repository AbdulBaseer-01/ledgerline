// Policy settings change the recommendations; categories and locations have validated CRUD.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const token = await page.evaluate(() => localStorage.getItem('ledgerline.token'));
  const api = async p => (await page.request.get('__API__' + p, { headers: { Authorization: 'Bearer ' + token } })).json();
  const ss = async () => (await api('/replenishment?page_size=500')).items.reduce((a, r) => a + r.safety_stock, 0);

  const base = await ss();
  await page.goto('__BASE__/settings?tab=replenishment');
  const settled = async (value) => {
    for (let i = 0; i < 50 && (await api('/settings')).service_level !== value; i++) await page.waitForTimeout(200);
  };
  await page.getByLabel('Target service level (%)').fill('99');
  await page.getByRole('button', { name: 'Save' }).click();
  await settled(0.99);
  const high = await ss();
  await page.getByLabel('Target service level (%)').fill('95');
  await page.getByRole('button', { name: 'Save' }).click();
  await settled(0.95);
  expect(high > base * 1.05, `service level had no effect (${base} -> ${high})`);
  expect((await api('/settings')).service_level === 0.95, 'setting not restored');

  await page.getByLabel('Review period (days)').fill('0');
  await page.getByRole('button', { name: 'Save' }).click();
  await page.getByText('Review period: whole number from 1 to 90').waitFor();
  await page.getByRole('button', { name: 'Discard changes' }).click();

  const name = 'E2E ' + (Date.now() % 100000);
  await page.goto('__BASE__/settings?tab=categories');
  await page.getByRole('button', { name: 'New category' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Save' }).click();
  await page.getByRole('dialog').getByText('Name is required').waitFor();
  await page.getByRole('dialog').getByLabel('Name').fill(name);
  await page.getByRole('dialog').getByRole('button', { name: 'Save' }).click();
  await page.getByRole('cell', { name, exact: true }).waitFor();
  await page.getByRole('button', { name: `Delete ${name}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('cell', { name, exact: true }).waitFor({ state: 'detached' });

  await page.goto('__BASE__/settings?tab=locations');
  await page.getByRole('button', { name: /^Delete / }).first().click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByText(/mark it inactive/).waitFor();
  return { safety_stock_units: { at95: Math.round(base), at99: Math.round(high) } };
}
