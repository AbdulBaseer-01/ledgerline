// Deletes close their dialog and refresh the list; protected records explain why they cannot be deleted.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const token = await page.evaluate(() => localStorage.getItem('ledgerline.token'));
  const api = async p => (await page.request.get('__API__' + p, { headers: { Authorization: 'Bearer ' + token } })).json();

  // a draft purchase order can be deleted outright
  await page.goto('__BASE__/purchase-orders');
  await page.getByRole('tab', { name: /^Draft/ }).click();
  const row = page.locator('tbody tr').first();
  await row.waitFor();
  const number = (await row.locator('button.mono').innerText()).trim();
  await row.click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog', { name: /Delete/ }).getByRole('button', { name: 'Delete draft' }).click();
  await page.getByRole('button', { name: number }).waitFor({ state: 'detached', timeout: 10000 });
  const left = (await api('/purchase-orders?q=' + number)).total;
  expect(left === 0, number + ' still exists');

  // a supplier with orders cannot be deleted
  await page.goto('__BASE__/suppliers');
  await page.getByRole('button', { name: /^Delete / }).first().click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click();
  await page.getByRole('dialog').getByText(/mark it inactive/).waitFor();
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click();

  // a new supplier without history can be added and deleted
  const name = 'E2E Supplier ' + (Date.now() % 100000);
  await page.getByRole('button', { name: 'New supplier' }).click();
  await page.getByRole('dialog').getByLabel('Name').fill(name);
  await page.getByRole('dialog').getByLabel('Email').fill('not-an-email');
  await page.getByRole('dialog').getByRole('button', { name: 'Add supplier' }).click();
  await page.getByRole('dialog').getByText('Enter a valid email address').waitFor();
  await page.getByRole('dialog').getByLabel('Email').fill('orders@example.com');
  await page.getByRole('dialog').getByRole('button', { name: 'Add supplier' }).click();
  await page.getByRole('heading', { name }).waitFor();
  await page.getByRole('button', { name: `Delete ${name}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true }).click();
  await page.getByRole('button', { name, exact: true }).waitFor({ state: 'detached', timeout: 10000 });
  return { deletedPO: number, supplier: 'added and deleted' };
}
