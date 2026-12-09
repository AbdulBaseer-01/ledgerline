// Retraining the original model from the model registry: progress is shown, the new version is evaluated and the
// promotion policy records a decision. Production changes only if that decision is "promote", which needs a
// like-for-like validation improvement of at least the configured margin; otherwise production is unchanged.
// With an engine in production (chosen by a suite) the new version is never comparable, so it stays archived.
// About a minute on the full dataset.
async page => {
  const expect = (cond, msg) => { if (!cond) throw new Error(msg); };
  const token = await page.evaluate(() => localStorage.getItem('ledgerline.token'));
  const api = async p => (await page.request.get('__API__' + p, { headers: { Authorization: 'Bearer ' + token } })).json();
  const before = await api('/models/active');
  await page.goto('__BASE__/models');
  await page.getByRole('button', { name: 'Retrain original model' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Start training' }).click();
  const banner = page.getByRole('status').filter({ hasText: 'Training' });
  await banner.waitFor({ timeout: 10000 });
  await banner.waitFor({ state: 'detached', timeout: 300000 });
  const list = await api('/models?engine=baseline');
  const latest = list.items[0];
  expect(latest.id !== before.id && ['active', 'archived'].includes(latest.status), 'training did not finish: ' + latest.status + ' ' + latest.error);
  expect(latest.metrics.wape > 0, 'new version has no metrics');
  const after = await api('/models/active');
  const decision = (await api('/models/decisions?limit=1')).items[0];
  expect(decision && decision.trigger === 'retrain' && decision.challenger_version === latest.version, 'no promotion decision recorded for the retrain');
  expect(decision.incumbent_version === before.version, 'decision names the wrong incumbent');
  if (decision.outcome === 'promote') {
    expect(after.id === latest.id, 'promoted version is not in production');
    const runs = await api('/forecasts/runs?limit=1');
    expect(runs[0].model_version === latest.version, 'forecasts not regenerated with the new model');
  } else {
    expect(decision.outcome === 'retain' && latest.status === 'archived', 'kept decision but the new version is ' + latest.status);
    expect(after.id === before.id, 'production model changed without a promote decision');
  }
  if (before.engine !== 'baseline') expect(decision.outcome === 'retain', `retrained original model replaced the ${before.engine} production model`);
  await page.getByRole('heading', { name: 'Production decisions' }).waitFor({ timeout: 10000 });
  return { production_before: before.version, production_after: after.version, retrained: latest.version, outcome: decision.outcome, reason: decision.reason };
}
