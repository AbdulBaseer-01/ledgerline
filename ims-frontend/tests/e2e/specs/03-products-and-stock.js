// Product lifecycle and the stock ledger: create with an opening balance, validation, duplicate SKU,
// adjustment (and the no-negative-stock guard), a sale, ledger consistency, archive on delete.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const token = await page.evaluate(() => localStorage.getItem('ledgerline.token'));
  const api = async p => (await page.request.get('__API__' + p, { headers: { Authorization: 'Bearer ' + token } })).json();
  const SKU = 'E2E-' + (Date.now() % 1000000);

  await page.goto('__BASE__/products');
  await page.getByRole('button', { name: 'New product' }).click();
  const dlg = page.getByRole('dialog');
  await dlg.locator('button[form=product-form]').click();
  expect(((await dlg.innerText()).match(/is required/g) ?? []).length >= 3, 'required-field errors not shown');
  await dlg.getByLabel('Product name').fill('E2E Oat Milk 1L');
  await dlg.getByLabel('SKU').fill(SKU);
  await dlg.getByLabel('Category').selectOption({ label: 'Beverages' });
  await dlg.getByLabel('Supplier').selectOption({ label: 'Brightwater Beverages' });
  await dlg.getByLabel('Default location').selectOption({ index: 1 });
  await dlg.getByLabel('Selling price').fill('4.50');
  await dlg.getByLabel('Purchase price (unit cost)').fill('2.75');
  await dlg.getByLabel('Initial stock').fill('40');
  await dlg.locator('button[form=product-form]').click();
  await dlg.waitFor({ state: 'hidden' });
  const p = (await api('/products?q=' + SKU)).items[0];
  expect(p && p.on_hand === 40 && p.data_origin === 'user', 'product not persisted with its opening stock');

  await page.getByRole('button', { name: 'New product' }).click();
  await dlg.getByLabel('Product name').fill('Duplicate');
  await dlg.getByLabel('SKU').fill(SKU);
  await dlg.getByLabel('Selling price').fill('1');
  await dlg.getByLabel('Purchase price (unit cost)').fill('1');
  await dlg.locator('button[form=product-form]').click();
  await dlg.getByText(/already exists/).waitFor();
  await dlg.getByRole('button', { name: 'Cancel' }).click();

  await page.goto('__BASE__/products/' + p.id);
  await page.getByRole('button', { name: 'Adjust stock' }).click();
  const adj = page.getByRole('dialog');
  await adj.getByRole('radio', { name: 'Remove stock' }).click();
  await adj.getByLabel('Quantity').fill('50');
  await adj.getByText('Only 40 on hand').waitFor();
  expect(await adj.locator('button[form=adjust-form]').isDisabled(), 'removing more than on hand was allowed');
  await adj.getByLabel('Quantity').fill('10');
  await adj.getByLabel('Reason').fill('Damaged in transit');
  await adj.locator('button[form=adjust-form]').click();
  await adj.waitFor({ state: 'hidden' });
  expect((await api('/products/' + p.id)).on_hand === 30, 'adjustment not applied');

  await page.getByRole('button', { name: 'Record sale' }).click();
  const sale = page.getByRole('dialog');
  await sale.getByLabel('Quantity').fill('5');
  await sale.locator('button[form=sale-form]').click();
  await sale.waitFor({ state: 'hidden' });
  expect((await api('/products/' + p.id)).on_hand === 25, 'sale did not reduce stock');
  await page.getByText('Damaged in transit').first().waitFor();
  const moves = (await api('/stock-movements?page_size=50&q=' + SKU)).items;
  expect(moves.reduce((a, m) => a + m.quantity, 0) === 25 && moves.length === 3, 'ledger does not match the balance');

  // direct API guard: the server also refuses negative stock
  const r = await page.request.post('__API__/inventory/adjust', {
    headers: { Authorization: 'Bearer ' + token },
    data: { product_id: p.id, warehouse_id: moves[0].warehouse_id, kind: 'reduction', quantity: 999, reason: 'e2e' },
  });
  expect(r.status() === 409, 'server should refuse negative stock with 409, got ' + r.status());

  await page.goto('__BASE__/products');
  await page.getByPlaceholder('Search name or SKU').fill(SKU);
  await page.getByRole('button', { name: 'Delete E2E Oat Milk 1L' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').waitFor({ state: 'hidden' });
  expect((await api('/products/' + p.id)).is_active === false, 'product with history should be archived');
  return { sku: SKU, on_hand: 25, movements: moves.map(m => m.movement_type) };
}
