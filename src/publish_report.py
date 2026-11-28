"""Publish release prose and reproduction artifacts from metric JSON evidence."""
import json
from pathlib import Path
from .render_baseline import render
from .make_figures import generate as make_figures

ROOT=Path(__file__).resolve().parents[1]
MET=ROOT/'outputs/metrics'


def read(name):return json.loads((MET/name).read_text())


def pdf_table(match):
    """Render these small publication tables without Pandoc longtable internals."""
    import re
    lines = match.group(0).strip().splitlines()
    cells = [[cell.strip() for cell in line.strip().strip('|').split('|')] for line in lines]
    alignment = ''.join('r' if cell.endswith(':') else 'l' for cell in cells[1])
    def escape(value):
        for old, new in [('&', r'\&'), ('%', r'\%'), ('_', r'\_'), ('#', r'\#')]:
            value = value.replace(old, new)
        return re.sub(r'\*\*(.*?)\*\*', lambda m:r'\textbf{'+m.group(1)+'}', value)
    rows = [' & '.join(escape(cell) for cell in row)+r' \\' for row in [cells[0]]+cells[2:]]
    return ('```{=latex}\n'+r'\begin{table}[H]\centering\small\setstretch{1.08}'+'\n'
            +r'\rowcolors{2}{rowshade}{white}'+ '\n'+r'\begin{tabular}{'+alignment+'}\n'
            +'\n'.join(rows)+'\n'+r'\end{tabular}\end{table}'+'\n```\n')


def generate():
    s=read('forecast_benchmark.json');q=read('quality_audit.json')['authorities'];e=read('event_validation.json');d=read('operator_diagnostics.json');v=read('forecast_sensitivity.json')['variants'];replay=read('replay_audit.json')
    spec=json.loads((ROOT/'config/holdout.json').read_text());frozen=json.loads((ROOT/'config/frozen_benchmark.json').read_text())
    model=s['candidate'];ub=s['upper95'][str(s['block_days'])]
    rows={(r['balancing_authority'],r['method']):r for r in s['authority_metrics']}
    baseline=render()
    def diagnostic(ba,shift=0,target='adjusted'):return next(r for r in d['diagnostics'] if r['authority']==ba and r['shift_hours']==shift and r['target']==target)
    c=diagnostic('CISO');ld=diagnostic('LDWP')
    headline=f"Across {s['eligible_days']} matched delivery days, the geometric mean of the five authority-level model-to-operator MAE ratios was {s['g']:.3f}, with a one-sided 95% upper bound of {ub:.3f}. A ratio of 1 denotes parity. The result supports retaining the operator forecasts across the five authorities. The model recorded lower mean daily errors for CISO ({rows['CISO',model]['daily_mae_mw']:,.0f} versus {rows['CISO','authority']['daily_mae_mw']:,.0f} MW) and LDWP ({rows['LDWP',model]['daily_mae_mw']:,.0f} versus {rows['LDWP','authority']['daily_mae_mw']:,.0f} MW), but interpreting those differences requires checking demand definitions and hour alignment."
    queue=f"BANC's retrospective queue changed from {q['BANC']['queue_counts'][0]} to {q['BANC']['queue_counts'][1]} to {q['BANC']['queue_counts'][2]} flagged hours as adjusted readings and then the revised peak were applied."
    event_runs=[r for r in e['runs'] if r['field']=='adjusted' and r['review_budget']==12]
    event_sentence=' '.join(f"In {r['start'][:4]}, both rules captured {len(r['rules']['demand']['hits'])} of {len(r['documented_event_days'])} catalog event days at a {r['review_budget']}-day review budget." if r["documented_event_days"] else f"No qualifying event days occurred in {r['start'][:4]}." for r in event_runs)+' Recall is undefined when no qualifying event exists.'
    oasis_forecast=[r['mae_difference_mw'] for r in d['oasis_comparisons'] if r['authority']=='CISO' and r['market']=='DAM']
    oasis_actual=[r['mae_difference_mw'] for r in d['oasis_comparisons'] if r['authority']=='CISO' and r['eia_field']=='actual']
    oasis_finding=f"Across the seasonal weeks, CISO EIA forecasts agree with OASIS DAM within {min(oasis_forecast):.2f}-{max(oasis_forecast):.2f} MW mean absolute difference, but adjusted actuals differ by {min(oasis_actual):,.0f}-{max(oasis_actual):,.0f} MW. LDWP's sampled ratio changes from {v['seasonal_original_adjusted']['ratios']['LDWP']:.3f} to {v['seasonal_oasis_actual']['ratios']['LDWP']:.3f} when OASIS actuals replace its EIA target. This supports a demand-definition caveat, not a superiority claim."
    caveat=f"The post-freeze shift check lowers CISO operator hourly MAE from {c['overall']['mae_mw']:,.1f} to {diagnostic('CISO',1)['overall']['mae_mw']:,.1f} MW when demand is taken from the following UTC hour. This does not establish the correct timestamp convention. {oasis_finding}"
    table=['| Authority | Model daily MAE (MW) | Operator daily MAE (MW) | Ratio |','| --- | ---: | ---: | ---: |']
    for ba in sorted(q):
        a=rows[ba,model]['daily_mae_mw'];b=rows[ba,'authority']['daily_mae_mw'];table.append(f'| {ba} | {a:,.1f} | {b:,.1f} | {a/b:.3f} |')
    table.append(f"| **G (geometric mean)** | | | **{s['g']:.3f}** |")
    alignment = [r for r in d['oasis_alignment_checks'] if r['authority']=='CISO']
    def differences(shift, winter):
        return [r['mae_difference_mw'] for r in alignment if r['shift_hours']==shift and r['start'].startswith('202512')==winter]
    shifted, original = differences(1,False), differences(0,False)
    caveat = (f"In the April, July and October daylight-time weeks, EIA CISO demand matched OASIS actuals with a mean absolute difference of {min(shifted):.0f} to {max(shifted):.0f} MW after a one-hour shift, compared with {min(original):,.0f} to {max(original):,.0f} MW unshifted. In the December standard-time week, the unshifted series fit best at {differences(0,True)[0]:.0f} MW. These four weeks indicate a one-hour labeling offset in EIA CISO demand during daylight time. The operator forecast’s midday shortfall persists against OASIS actuals and remains unexplained. The EIA files report no CISO battery generation. G exceeds parity in every variant. The full-window estimates range from {min(r['g'] for k,r in v.items() if not k.startswith('seasonal')):.3f} to {s['g']:.3f}. Seasonal OASIS substitutions reach {max(r['g'] for r in v.values()):.3f}.")
    table='\n'.join(table)
    variants=['| Post-freeze target variant | G | Upper bound | Days |','| --- | ---: | ---: | ---: |']
    for name,r in v.items():variants.append(f"| {name.replace('_',' ')} | {r['g']:.3f} | {r['upper95']:.3f} | {r['eligible_days']} |")
    variants='\n'.join(variants)
    cross=['| Authority and field | Season | Hours | EIA minus OASIS bias (MW) | Mean absolute difference (MW) |','| --- | --- | ---: | ---: | ---: |']
    for r in d['oasis_comparisons']:
        if r['eia_field']=='actual':cross.append(f"| {r['authority']} adjusted demand | {r['start'][:8]} | {r['matched_hours']} | {r['bias_eia_minus_oasis_mw']:,.1f} | {r['mae_difference_mw']:,.1f} |")
    cross='\n'.join(cross)
    block=', '.join(f"{k}-day blocks: {value:.3f}" for k,value in sorted(s['upper95'].items(),key=lambda x:int(x[0])))
    sections=[]
    def section(title,text):sections.append((title,text.strip()))
    section('Business questions and decisions',f'''The release supports retaining operator forecasts and auditing demand definitions before considering a model shadow trial. {headline}

The forecast comparison asks whether a local issue-time model improves proportional error across the California authorities. A separate revision question asks which hours enter or leave a retrospective review queue when EIA changes demand. The event question asks whether a composite daily ranking captures documented alerts at the same review workload as a demand-only rule.

{queue} {event_sentence}

No adoption margin has been specified. The frozen comparison does not justify deployment. The review queue is an analyst workload device. A high score does not establish an emergency or causation.''')
    related='''Load forecasting research favors clear baselines and careful use of weather and calendar information (Hong & Fan, 2016; Hyndman & Athanasopoulos, 2021). Gradient boosting performed well in GEFCom2012 (Ben Taieb & Hyndman, 2014). LightGBM (Ke et al., 2017) and Prophet (Taylor & Letham, 2018) provide practical model choices, but neither guarantees improvement over an operator with access to weather forecasts. This project uses no future observed weather and treats its archived comparison as retrospective because original publication vintages are unavailable.

Accuracy measures affect the conclusion. Hyndman and Koehler (2006) explain problems with percentage errors near zero. Davydenko and Fildes (2013) motivate geometric-mean relative MAE, which gives small and large authorities equal proportional weight. Künsch (1989) supports resampling blocks of dependent observations; this release resamples delivery days jointly across authorities. Diebold and Mariano (1995) and Harvey et al. (1997) provide tests and a small-sample correction for additional comparisons. Those tests are recommendations for future analysis, not completed release evidence.

Data cleaning also changes what a forecast is judged against. Ruggles et al. (2020) screen and impute hourly electricity demand; de Chalendar and Benson (2021) reconcile electricity data using physical balances. These studies motivate checking demand definitions and revisions before interpreting a lower error as better forecasting. EIA monitor documentation and CAISO OASIS documentation supply the operational definitions. Their archived data do not establish what was available at forecast issue time.

Composite indicators require external validation and sensitivity checks (Nardo et al., 2008). Saito and Rehmsmeier (2015) motivate precision and recall for rare events, while Fagerland et al. (2013) compare paired binary tests. Here documented CAISO alerts supply independent labels, and both rankings receive the same review budget. The sparse event record does not support a detector-superiority claim. Paired-test recommendations do not imply that such a test has been run.

The longer literature review identifies four gaps, understood as findings of a narrative search rather than proof that no prior work exists. **First, operator benchmarking:** existing gray-literature comparisons narrow the novelty claim; this project contributes explicit issue-time assumptions, proportional scoring and dependence-aware intervals. **Second, revision consequences:** it traces how revised readings and revised peaks separately change a review queue. **Third, composite validation:** it compares a composite with demand alone against documented alerts at equal workload and reports the limits of sparse labels. **Fourth, small-authority coverage:** it reports BANC, LDWP, IID and TIDC separately alongside CISO, so a large system cannot conceal their errors.'''
    section('Related work',related)
    section('Data and provenance',f'''The forecast comparison uses archived EIA bulk vintages whose digests are recorded in the [source manifest](../data/manifest/benchmark_sources.json). The saved hourly parquet matches the published freeze hash. The separate historical quality snapshot has its own manifest and is not interchangeable with the forecast study's later bulk inputs.

The frozen test begins {s['start']} and ends before {s['end_exclusive']}. It contains {s['intended_hours']:,} intended authority-hours. Eligibility leaves {s['matched_hours']:,} matched hours across {s['eligible_days']} common delivery days. Missing observations are not silently filled for evaluation. Source anomalies are flagged and retained. Duplicate handling and observed zeros are explicit quality categories.

Post-freeze OASIS downloads cover spring, summer, autumn and winter weeks. Every accepted ZIP was checked for its report item, market identifier, unique hourly CAISO timestamps, numeric MW values and complete requested coverage. HTTP success alone was insufficient. Raw inputs stay outside version control. The download manifest records request attempts, response outcomes and hashes. The holdout EIA files retrieved for storage checks match their frozen source digests.

Acquisition code first appears in the scoring commit and is outside the frozen code-hash list. The freeze tag was added after scoring and establishes replay resolution, not the time of scoring. See [freeze scope](freeze_scope.md).''')
    section('Quality audit and sequential attribution',f'''{queue} This sequential calculation separates a reading change from a threshold change. It avoids attributing every membership difference to the observation alone.

RQ2 uses authority-hours with both reported and adjusted demand in the historical snapshot. The initial queue divides reported demand by the reported peak, rounds the percentage to two decimals, and applies the fixed threshold. The intermediate queue substitutes adjusted demand while holding that original peak fixed. The final queue also substitutes the adjusted peak. Each transition reports retained, entered and exited hours.

The BANC reported peak is {q['BANC']['reported_peak']:,.0f} MW and the adjusted peak is {q['BANC']['adjusted_peak']:,.0f} MW. A revised maximum changes the denominator for every eligible hour. The final queue can therefore grow after the anomalous reported spike is corrected. This is a property of the retrospective rule and does not establish a change in actual operational risk.

The audit distinguishes missing calendar hours, observed nulls, zeros and conflicting duplicates. Balance residuals compare demand, net generation and interchange under each target version. Imbalance or a revision is flagged for interpretation rather than deleted to improve a score. The historical queue evidence remains separate from the later full-window forecast evaluation.''')
    section('Methodology: issue time and predictors',f'''The model issues its forecast at {spec['issue_hour_pacific']}:00 Pacific on the day before delivery. Each hourly record is identified by the UTC time when its interval ends. Its delivery day is the Pacific date when that interval starts. Days therefore keep their actual number of hours when daylight-saving time changes.

To allow for reporting delay, the model uses recent readings only up to {spec['assumed_reporting_delay_hours']} hour before issue time. This is an assumption, not proof that the archived version was available then. Later bulk-file revisions may appear in historical model inputs. The archived operator forecast has the same limitation: the bulk file alone does not prove its original publication time.

The model uses delivery hour, weekday and the time from issue to delivery. Demand inputs include the same local hour in the previous week, a recent average and the last reading allowed by the cutoff. If the previous-week local time occurs twice or does not exist because the clocks change, that input is unavailable. Models learn from reported historical demand. Their main retrospective score uses adjusted demand. Saved forecasts can be scored against another demand version without training again.

Training uses only outcomes before the earliest permitted cutoff in the next evaluation window. The entire final validation delivery day is dropped because its outcomes would arrive after the first test forecast was issued. This prevents a boundary leak but cannot recover missing publication vintages. Changing the availability rule requires a new development experiment; it must not change the frozen result.''')
    section('Methodology: windows, selection and inference',f'''Models are chosen using a development period from {spec['validation_start']} up to, but not including, {spec['test_start']}. The candidates are {', '.join(spec['candidate_pool'])}. The frozen selection chose {model}. The ranking is an observed result; unfavorable authority results are kept.

For each authority and delivery day, we average the size of the hourly errors, ignoring their sign. This is mean absolute error (MAE), measured in MW. Every method is scored on the same matched hours. We then average daily MAE over common eligible days and divide the model's value by the operator's value. Below 1 means the model has lower error. G combines the five authority ratios by taking the exponential of their average logarithm: their geometric mean. Each authority receives equal proportional weight and each eligible day receives equal weight within an authority. Pooling MW errors would instead favor large systems.

A day qualifies only if at least {spec['minimum_daily_fraction']:.0%} of its actual intervals have an observed target and forecasts from every comparator. A day enters the joint comparison only when all authorities qualify. Undefined or nonpositive ratios stop the logarithm-based inference. We report coverage beside the score to make exclusions visible.

To estimate uncertainty, we repeatedly draw blocks of consecutive eligible delivery days, keeping authorities paired, and recalculate the ratios and G. This moving-block bootstrap uses {spec['replicates']:,} draws and random seed {spec['seed']}. The upper bound is the {spec['confidence']:.0%} quantile of those draws. Development-period error dependence selected {frozen['block_days']}-day blocks. The frozen checks with other block lengths give {block}. An upper bound above 1 does not support deployment.''')
    section('Methodology: revisions, events and definitions',f'''The checks added after the freeze keep forecasts fixed and change the demand version or hour alignment. Reported and adjusted demand are scored separately. A negative shift pairs a forecast at UTC hour t with demand from an earlier hour. Losing hours at the ends can change which days qualify, so every version reports its own coverage. A shift is a diagnostic; it does not by itself establish the correct clock convention.

For LDWP only, an exploratory storage calculation adds battery net generation when it is negative to adjusted demand. All other authorities keep their targets. The holdout files have no observed dedicated CISO battery values, so they cannot support a CISO storage correction. The calculation removes net charging only when total battery generation is negative. It cannot recover gross charging, separate simultaneous fleet charging and discharge, or subtract integrated, pumped or other storage. Official reporting instructions and the source's definitions must agree before this can be called a corrected target.

OASIS actual demand and day-ahead-market (DAM) reports are matched by UTC interval-ending time. CA ISO-TAC maps to CISO; LADWP maps to LDWP. In the seasonal checks, only these authorities receive replacement targets and, optionally, replacement operator forecasts. Others retain EIA values. Seasonal G is compared with the baseline for those same sampled weeks, not the full-window headline.

For event screening, normalization uses only trailing observations. A day's score is its highest hourly score; a daily coverage rule excludes sparse days. Within each annual window, demand-only and composite rankings select the same number of review days under both reported and adjusted demand. The composite combines normalized demand, import reliance and forecast surprise. These same-day inputs support retrospective screening, not a day-ahead alert claim. Catalog coverage is checked and missed alerts are retained. Recall is undefined in a year with no qualifying events.''')
    section('Results: frozen headline',f'''{headline}

{table}

Coverage is {s['matched_hours']:,} matched authority-hours from {s['intended_hours']:,} intended over {s['eligible_days']} matched delivery days. Reported-demand sensitivity gives G = {s['reported_target_g']:.3f}. The upper bound remains above parity, so changing the retrospective target does not provide systemwide adoption evidence.

![Figure 1. Relative error favors retaining the operator forecasts in the aggregate. The orange interval connects G to its one-sided upper bound. Source: forecast_benchmark.json.](../assets/figures/relative_mae.png)

{queue} The queue result is descriptive and concerns the separate historical quality snapshot.''')
    section('Results: post-freeze sensitivity',f'''{caveat}

{variants}

The storage proxy and shifted targets do not change the published headline. Seasonal OASIS substitutions have a different support from the full-window comparison. Their per-authority ratios and coverage are available in the [sensitivity JSON](../outputs/metrics/forecast_sensitivity.json).

CISO operator mean bias is {c['overall']['bias_mw']:,.1f} MW and LDWP mean bias is {ld['overall']['bias_mw']:,.1f} MW under adjusted demand. Persistent level and hour-of-day differences support further definition checks. They do not establish which demand convention should be used.

![Figure 2. CISO operator bias varies by local delivery hour, motivating alignment and definition checks. Source: operator_diagnostics.json.](../assets/figures/ciso_bias.png)

{event_sentence} The event catalog is too sparse to establish detector superiority.''')
    section('Limitations and ethical considerations',f'''The strict full-JSON frozen replay fails in the tested environment. Two repeated fits are {'identical' if replay['repeat_byte_identical'] else 'different'} within that environment. Only Prophet authority metrics differ from the publication. LightGBM, authority, previous-week, moving-average and headline fields match exactly. The fit sets no explicit Prophet seed or thread count. The original runtime is unavailable and the cause remains unresolved. The published JSON has been preserved.

The retrospective source archive cannot establish original release-time availability. Adjusted targets can differ from operationally observed demand. The storage proxy cannot identify a physically complete demand correction. Hour shifts can reduce error simply by aligning recurring shapes differently. Seasonal OASIS checks are a limited sample rather than a full-period reconstruction.

Small authorities have equal proportional weight in G. This is a stated decision metric rather than a claim about total system MW impact. The adoption margin remains unspecified. Peak-hour performance and coverage must accompany the aggregate. A sparse alert catalog prevents stable precision or recall comparisons, and transmission-driven events need predictors beyond demand.

The analysis uses public aggregate operational records and contains no customer-level demand. Its main ethical risk is overstating reliability, emergency detection or model readiness. Preserve flagged anomalies, disclose missing forecasts, separate unavailable output from zero demand, and retain source revisions for audit. Avoid presenting a retrospective score as a dispatch recommendation or a warning service.''')
    section('Engineering, monitoring and next steps',f'''The release demonstrates isolated fixture execution and transactional interval publication. 

The interval stage requires unique complete authority-hour coverage within a half-open UTC interval. A manifest hashes the staged payload. Publication uses one transaction for revision history, current values and batch metadata. An injected failure leaves prior data intact. A retry publishes the complete interval, and an older replay cannot supersede a newer vintage. The forecast-status table separately records unavailable output and timely authority fallback.



Monitoring should track the most recent complete publication, expected authority-hours, duplicate and null counts, source-vintage changes, unavailable forecasts and operator fallback latency. Investigate definition drift when persistent hourly bias changes. Retain separate target-version dashboards rather than mixing revised and reported demand.

### Verification status

| Item | Status | Evidence |
| --- | --- | --- |
| Fixture pipeline | Verified | 48 tests passed in the hosted fixture step. |
| PostgreSQL transaction | Verified | Hosted PostgreSQL service test passed. |
| Frozen replay | Partial | All fields outside Prophet matched. |
| Continuous deployment | Not verified | No observed unattended service run. |''')
    refs=(ROOT/'docs/references.md').read_text().split('## References\n',1)[1].strip()
    section('References',refs)
    report='# California grid analytics report\n\n'+'\n\n'.join('## '+title+'\n\n'+text for title,text in sections)+'\n'
    (ROOT/'docs/report.md').write_text(report)
    readme=f'''# California Grid Analytics

Audited demand revisions, day-ahead forecast comparisons and reproducible interval operations.

### Executive summary

{headline}

{queue} {event_sentence}

{caveat}

### Results

{table}

![Relative MAE by authority](assets/figures/relative_mae.png)

The aggregate ratio and its upper bound support retaining operator forecasts.

![CISO operator bias by local hour](assets/figures/ciso_bias.png)

The hourly bias pattern requires demand-definition and timestamp checks before interpreting CISO model gains.

### Reproduce

```bash
python -m pip install -r requirements-release.txt
make demo
make report
```

The demo creates isolated synthetic inputs, runs the pipeline and executes the tests. Reports read saved metric JSON. Archived inputs are needed for the strict frozen replay:

```bash
python -m src.replay_benchmark --freeze-ref spec-frozen-v1
```

### Pipeline and repository map

```mermaid
flowchart LR
  A[EIA vintages and manifests] --> B[Validate and flag]
  B --> C[Transactional interval store]
  B --> D[Frozen forecasts and paired evaluation]
  D --> E[Metrics JSON]
  E --> F[Report and monitoring]
```

The pipeline preserves revisions and separates frozen evaluation from post-freeze checks.

`src/` holds analysis and publication code. `dags/` holds interval orchestration. `config/` records the frozen design. `outputs/metrics/` holds versioned evidence. `tests/` exercises contracts. `docs/` explains findings and limits.

### Verification and further reading

[Verification status](docs/report.md#verification-status) · [APA references](docs/references.md)

[Employer PDF](reports/California_Grid_Analytics_Report_Sileshi_Hirpa.pdf) · [Full report](docs/report.md) · [Literature review](docs/literature_review.md) · [Implementation audit](docs/implementation_audit.md) · [Freeze scope](docs/freeze_scope.md) · [Tableau Public (historical dashboard)](https://public.tableau.com/app/profile/sileshi.hirpa1285/viz/CaliforniaGridStressMonitoringDashboard/ExecutiveOverview)

<details>
<summary>Historical exploratory snapshot</summary>

<!-- baseline:start -->
{baseline}
<!-- baseline:end -->

</details>
'''
    (ROOT/'README.md').write_text(readme)
    # Publication pages are assembled explicitly for predictable employer layout.
    page_text=[('Executive summary',headline+'\n\n'+queue+'\n\n'+event_sentence+'\n\n'+caveat)]
    page_text += [('Contents','\\tableofcontents')]
    page_text += [('Business questions, data and provenance',sections[0][1].split('\n\n',1)[1]+'\n\n'+sections[2][1])]
    page_text += [sections[1]]
    page_text += [sections[i] for i in [3,4,5,6,7,8,9,10]]
    page_text += [('References',refs)]
    appendix='''The report builds with `make report`. The demo runs with `make demo`. A fresh clone needs only release dependencies for these saved-metric outputs. Run `python -m src.replay_benchmark --freeze-ref spec-frozen-v1` after restoring the hash-matching archived hourly parquet. Its actual strict comparison outcome must be retained.

Run `python -m src.operator_diagnostics` after restoring saved predictions, the validated OASIS ZIPs and manifest-matching EIA holdout files. Run `python -m src.event_validation .artifacts/benchmark/hourly.parquet` to recompute the retrospective event comparison. These are post-freeze analyses and must not overwrite the published forecast metrics.

G is the geometric mean of authority-level model-to-operator mean daily MAE ratios. MAE and bias are in MW. Bias is forecast minus demand. Coverage counts matched authority-hours and common eligible delivery days. A negative demand shift uses demand from an earlier UTC hour. The upper bound is a one-sided moving-block bootstrap quantile.

The local results notebook reads metric JSON and can optionally inspect archived saved predictions. The historical exploratory notebook is superseded. Raw data, database files, secrets and transient report previews are excluded from version control.

The component inventory records the full source commit for individual file ports. No bundle history was merged into the release branch. The freeze-scope audit records the immutable files and every replay difference. Reference checks are logged separately.'''
    page_text += [('Appendix: reproduction and metric definitions',appendix)]
    pdf=[]
    for title,text in page_text:
        text=text.replace('../assets/figures/relative_mae.png','assets/figures/relative_mae.pdf').replace('../assets/figures/ciso_bias.png','assets/figures/ciso_bias.pdf')
        # Keep detailed variants in the web report to fit the PDF results page.
        if title=='Results: post-freeze sensitivity':
            text=text.replace(variants, '\n'.join(variants.splitlines()[:2]+[line for line in variants.splitlines()[2:] if 'shift' in line]))
        if title=='Engineering, monitoring and next steps':
            text+='\n\n![Figure 3. The pipeline preserves revisions and separates evaluation from publication. Source: interval and publication module contracts.](assets/figures/architecture.pdf)'
        if title=='Results: frozen headline':
            text=text.rsplit('\n\n'+queue,1)[0]
        if title=='Results: post-freeze sensitivity':
            short='\n'.join(variants.splitlines()[:2]+[line.replace('adjusted shift','Adjusted hour shift').replace('reported shift','Reported hour shift') for line in variants.splitlines()[2:] if 'shift' in line])
            text=f"{oasis_finding}\n\n{short}\n\nHour shifts are diagnostics. The LDWP-only net-charging proxy is exploratory. Full variant definitions and coverage are in the web report.\n\n![Figure 2. CISO operator bias varies by delivery hour. Source: operator_diagnostics.json.](assets/figures/ciso_bias.pdf)"
        import re
        text=text.replace('### Verification status', '## Verification status')
        if title=='References':
            text=re.sub(r'https?://[^\s]+', lambda m:'<'+m.group(0)+'>', text)
            text='```{=latex}\n\\begin{apareferences}\n```\n\n'+text+'\n\n```{=latex}\n\\end{apareferences}\n```'
        text=re.sub(r'!\[(.*?)\]\((assets/figures/[^)]+)\)', lambda m:'\\begin{center}\n\\includegraphics[width=4.9in]{'+m.group(2)+'}\n\\end{center}\n\n\\figurecaption{'+m.group(1).replace('_', r'\_')+'}',text)
        text=re.sub(r'(?m)^\|[^\n]+\|\n\|[ :|\-]+\|\n(?:\|[^\n]+\|(?:\n|$))+', pdf_table, text)
        pdf.append(('\\clearpage\n\n' if pdf else '')+('\\tableofcontents' if title=='Contents' else '# '+title+(' {.unnumbered}' if title=='Related work' else '')+'\n\n'+text))
    (ROOT/'reports/report_body.md').write_text('\n\n'.join(pdf)+'\n')
    make_figures()


if __name__=='__main__':generate()
