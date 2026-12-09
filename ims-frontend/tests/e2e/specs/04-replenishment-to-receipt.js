// Recommendations become purchase orders (with an edited quantity), the order moves through
// approval, and receiving it adds stock through the ledger and clears the recommendation.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const token = await page.evaluate(() => localStorage.getItem('ledgerline.token'));
  const api = async p => (await page.request.get('__API__' + p, { headers: { Authorization: 'Bearer ' + token } })).json();

  await page.goto('__BASE__/replenishment?actionable=1');
  const first = page.getByRole('checkbox', { name: /^Select .* at / }).first();
  await first.waitFor();
  const label = await first.getAttribute('aria-label');
  const [, product, location] = label.match(/^Select (.*) at (.*)$/);
  await page.getByRole('spinbutton', { name: `Order quantity for ${product} at ${location}` }).fill('480');
  await first.check();
  await page.getByRole('button', { name: 'Review and create' }).click();
  const dlg = page.getByRole('dialog');
  await dlg.getByText('480 ×').waitFor();
  await dlg.getByRole('button', { name: /^Create 1 order$/ }).click();
  await page.waitForURL(/purchase-orders\?id=\d+/, { timeout: 15000 });
  const id = Number(new URL(page.url()).searchParams.get('id'));
  let po = await api('/purchase-orders/' + id);
  expect(po.status === 'draft' && po.items[0].quantity_ordered === 480 && po.source === 'recommendation', 'PO not created from the recommendation');
  const rec = (await api('/replenishment?product_id=' + po.items[0].product_id + '&warehouse_id=' + po.warehouse_id)).items[0];
  expect(rec.incoming === 480, 'open draft PO not counted as incoming');
  const before = rec.on_hand;

  const det = page.getByRole('dialog');
  for (const step of ['Submit for approval', 'Approve', 'Mark as ordered']) {
    await det.getByRole('button', { name: step }).click();
    await page.waitForTimeout(600);
  }
  await det.getByRole('button', { name: 'Receive stock' }).click();
  await page.getByRole('dialog').getByRole('button', { name: /^Receive \d+ units$/ }).click();
  await page.getByRole('dialog').locator('[aria-current=step]').filter({ hasText: 'Received' }).waitFor();
  po = await api('/purchase-orders/' + id);
  const after = (await api('/replenishment?product_id=' + po.items[0].product_id + '&warehouse_id=' + po.warehouse_id)).items[0];
  expect(po.status === 'received' && po.items[0].quantity_received === 480, 'PO not received');
  expect(after.on_hand === before + 480 && after.incoming === 0, 'receipt did not update stock');
  const moves = (await api('/stock-movements?page_size=5&movement_type=purchase_receipt')).items;
  expect(moves.some(m => m.reference_id === id && m.quantity === 480), 'no purchase-receipt movement in the ledger');
  return { po: po.po_number, product, location, on_hand: [before, after.on_hand] };
}
