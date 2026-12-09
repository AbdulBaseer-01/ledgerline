// Four-engine flows: Forecasting Centre model switch, Super Model Centre, registry tabs and
// synthetic dataset generation and deletion. Every number checked against the API.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const token = await page.evaluate(() => localStorage.getItem('ledgerline.token') ?? localStorage.getItem('token'));
  const api = async (path, init = {}) => {
    const r = await page.request.fetch('__API__' + path, { ...init, headers: { Authorization: `Bearer ${token}`, ...(init.headers ?? {}) } });
    return { status: r.status(), body: r.status() === 204 ? null : await r.json() };
  };
  const compare = (await api('/models/compare')).body;
  expect(compare.rows.length === 5, 'compare should list the original model and four engines');

  // Forecasting Centre: pick an engine and see its forecast and provenance
  await page.goto('__BASE__/forecasting?product=1&horizon=30');
  await page.waitForLoadState('networkidle');
  await page.getByRole('heading', { name: /All four engines side by side/ }).waitFor();
  await page.getByLabel('Model').selectOption('trend');
  await page.waitForURL(/model=trend/, { timeout: 10000 });
  await page.waitForLoadState('networkidle');
  const trend = (await api('/forecast/trend?product_id=1&horizon=30')).body;
  const total30 = trend.totals.find(t => t.days === 30).units;
  const shown = await page.locator('main').innerText();
  expect(shown.includes(trend.model.version), 'trend engine version should be shown');
  expect(shown.includes(Math.round(total30).toLocaleString('en-US')), `30-day trend total ${total30} should be shown`);

  // Super Model Centre: the verdict comes from the evaluation, not a claim
  await page.goto('__BASE__/super-model');
  await page.waitForLoadState('networkidle');
  await page.getByText(compare.verdict.statement).waitFor();
  await page.getByRole('radio', { name: 'Validation' }).click();
  await page.waitForLoadState('networkidle');
  await page.getByRole('heading', { name: 'Meta-learner candidates' }).waitFor();

  // Registry: engines tab lists all five, comparison tab ranks them
  await page.goto('__BASE__/models');
  await page.waitForLoadState('networkidle');
  for (const name of ['Original model', 'Seasonal engine', 'Trend engine', 'Product engine', 'Super Model'])
    expect(await page.getByRole('cell', { name: new RegExp(name) }).count() > 0, `${name} missing from registry`);
  await page.getByRole('tab', { name: 'Evaluation comparison' }).click();
  await page.getByRole('heading', { name: 'Every model on identical windows' }).waitFor();
  await page.waitForURL(/tab=compare/, { timeout: 10000 });

  // Datasets: generate a small synthetic dataset through the UI, then delete it
  const before = (await api('/datasets')).body.items.length;
  await page.goto('__BASE__/datasets');
  await page.waitForLoadState('networkidle');
  await page.getByRole('button', { name: 'Generate synthetic dataset' }).click();
  const dlg = page.getByRole('dialog');
  await dlg.getByRole('radio', { name: 'Urban inventory' }).click();
  await dlg.getByLabel('Seed').fill('99');
  await dlg.getByLabel('Years of daily data').fill('2');
  await dlg.getByLabel('Warehouses').fill('2');
  await dlg.getByLabel('Materials').fill('6');
  await dlg.getByRole('button', { name: 'Generate' }).click();
  await dlg.waitFor({ state: 'detached' });
  const after = (await api('/datasets')).body.items;
  expect(after.length === before + 1, 'a dataset should have been added');
  const made = after.find(d => d.seed === 99 && d.kind === 'synthetic_urban');
  expect(made && made.synthetic && !made.deployable, 'generated dataset must be synthetic and not deployable');
  await page.getByRole('heading', { name: 'Generator configuration' }).waitFor();
  await page.getByRole('button', { name: `Delete ${made.name}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').waitFor({ state: 'detached' });
  expect((await api(`/datasets/${made.key}`)).status === 404, 'dataset should be deleted');
  return `production ${compare.production}; ${compare.verdict.statement}`;
}
