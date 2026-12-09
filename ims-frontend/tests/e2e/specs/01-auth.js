// Sign-in: wrong password is rejected with a message, the demo account signs in, protected pages need a session.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  await page.goto('__BASE__/login');
  await page.evaluate(() => localStorage.clear());
  await page.goto('__BASE__/inventory');
  await page.waitForURL('**/login', { timeout: 10000 });
  await page.getByLabel('Email').fill('admin@demo.local');
  await page.getByLabel('Password').fill('wrong-password');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('alert').filter({ hasText: /incorrect|invalid/i }).waitFor({ timeout: 10000 });
  await page.getByLabel('Password').fill('demo1234');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.waitForURL('__BASE__/', { timeout: 15000 });
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor();
  expect(await page.evaluate(() => !!localStorage.getItem('ledgerline.token')), 'token not stored');
  return 'signed in';
}
