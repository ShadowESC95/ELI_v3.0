# The mathematics of ELI's cognition

The equations ELI uses to remember, judge, notice, follow a mood, learn, plan and reflect, read from the code. Each is given with the
file or function that works it out, so it can be checked there. Fitting a model to the hardware, handling sound and security have their own documents. [epistemic_dynamics.md](epistemic_dynamics.md) says why
each was chosen and what it took the place of.

A figure between 0 and 1 can mean several things, and this page keeps them apart:

- **a chance**: of something that will turn out true or false, and is compared with what happened (sections 1 to 3);
- **a strength**: how readily something comes to mind, or how much it matters (sections 4 to 6);
- **a ranking score**: only its order means anything (section 7);
- **a setting**: a number chosen by hand, named as such in section 17.

None of this is a claim that ELI feels or is conscious. The names (curiosity, awareness, interest) name what a figure is used for.

The order of it:

    observation → evidence → belief → prediction → error → learning → memory

## 1. Turning a score into a chance

`cognition/epistemics.py`. One calibration serves replies, claims, recalls, readings of a sentence, steps, acts, proposals and
lessons. The raw score *s* is put on the log-odds scale, and the features *f* of the case (how sure the model was of its words, how
far its samples agreed, and so on) are measured in spreads from their mean (`scale_of`), with a sign for each one missing:

```math
p = \sigma\!\left(\frac{w_0\,\operatorname{logit}(s) + \sum_k w_k z_k + b}{\sqrt{1 + \tfrac{\pi}{8}\,z^{\mathsf T} C z}}\right),
\qquad z_k = \frac{f_k-\bar f_k}{\mathrm{sd}_k},\quad \operatorname{logit}(s)=\ln\frac{s}{1-s},\quad \sigma(x)=\frac{1}{1+e^{-x}}
```

*C* is how unsure the weights still are (`apply_fit`, MacKay's approximation): a case unlike any seen before gets a chance nearer
even. The weights are the ones that best explain what really happened (*y* = 1 proved right, 0 wrong), held near "the score is the
chance" until there is evidence (`fit_model`, by Newton's method):

```math
\min_{w,b}\; -\sum_i \bigl[y_i\ln p_i + (1-y_i)\ln(1-p_i)\bigr] + \frac{(w_0-\mu_0)^2}{2\tau^2} + \frac{(b-\mu_b)^2}{2\tau^2}
+ \sum_{k=1}^{K}\frac{K\,(w_k-\mu_k)^2}{2\tau^2},\qquad \tau=1
```

For a kind as a whole the starting point is *w₀* = 1 and the rest 0; for one class within it, the kind's own fitted weights. With
no outcomes, the chance is the score.

## 2. Whether the chances are right

`epistemics.brier`, `epistemics.ece`. The mean squared miss, and the gap between what was said and what happened in each of the bands *B*:

```math
\mathrm{Brier}=\frac1N\sum_i (p_i-y_i)^2,\qquad
\mathrm{ECE}=\sum_{B}\frac{|B|}{N}\,\bigl|\,\bar y_B-\bar p_B\,\bigr|
```

Ask ELI how well calibrated it is and these are what it reads out, with the number of outcomes behind them.

## 3. Rates, and when one is shown worse than another

A rate from few cases leans on a wider one (`shrunk_rate`). *k* of *n* worked, the wider rate is *p₀*, and it counts as *m* cases:

```math
\hat p = \frac{k + m\,p_0}{n + m}
```

With nothing wider to lean on, *p₀* = ½ and *m* = 2. Where ELI has several parts to compare, their own spread *S* says what *m*
should be (`prior_strength`; *J* parts, *N* cases, mean rate μ):

```math
m = \frac{\mu(1-\mu)}{S - J\,\mu(1-\mu)/N} - 1
```

What is recent counts for more (`recency_weight`), a half after seven days:

```math
\omega = 2^{-\text{age}/7\,\text{days}}
```

One test decides everywhere whether *a* does worse than *b* (`compare`). Worse is shown when the first holds, no worse when the second does,
and otherwise ELI says neither:

```math
\frac{\hat p_b-\hat p_a}{\sqrt{\hat p(1-\hat p)\left(\frac1{n_a}+\frac1{n_b}\right)}}\ge 1.282
\qquad\qquad
\frac{m_a-m_b+0.10}{\sqrt{v_a+v_b}}\ge 1.282
```

*m* and *v* are the mean and variance of each rate's Beta posterior, and each side needs five settled cases. 2 of 10 against 80 of
100 is shown worse; 80 of 100 against 80 of 100 is shown no worse; 3 of 5 against 4 of 5 is neither. When many parts are looked at
together (`rank`), the share of false alarms is held to about a tenth: part *i* of *M*, by rising p-value, is flagged up to the
last with

```math
P_{(i)} \le \frac{i}{M}\,\bigl(1-\Phi(1.282)\bigr)
```

## 4. Forgetting

`memory/policy.strength`. A memory's strength halves every *H* days since it was last met or used:

```math
W = \max\!\left(0.05,\;\; \frac{h+1}{h+c+1}\; 2^{-\Delta t/H}\right),\qquad
H = H_0\,F\,(1+3I)\,\bigl(1+0.6\ln(1+U)\bigr)
```

*I* is its importance, *U* how often it was met again or helped, *F* who it came from (the person 1, ELI 0.5, a tool 0.35, the news
0.25, telemetry 0.15). *h* answers it went into were accepted and *c* corrected, so a memory corrected once stands at half until it
helps again. What the person said and marked as mattering (importance 0.85 or more) does not fade. A month after it was last met, a
memory of middling importance stands at 0.76 when the person said it, and at 0.57 when ELI did.

The half-life follows how often ELI is used (`adaptive_half_life_days`): with days of use *g* apart,

```math
H_0 = \min\bigl(120,\; 30\sqrt{\max(1,\operatorname{median} g)}\bigr)\ \text{days}
```

At 0.12 and under, a memory that ELI, a tool or the news left, that never helped, is moved to the archive. What the person said never is.

## 5. What comes to mind

`memory/policy.base_activation`, `activation`. ACT-R's rule: each past use adds to a memory's activation and fades with its age *t*
in days. The uses whose time was not kept (*r* of them) are spread between the oldest known one, *a*, and the first, *L*:

```math
B=\ln\!\left(\sum_j t_j^{-d} + r\,\frac{L^{1-d}-a^{1-d}}{(1-d)(L-a)}\right),\quad d=0.5,
\qquad A = B+\ln F+\ln(1+3I)
```

Memories of nearly the same thing compete (`compete`; *s* is the share of words two have in common), and what is left becomes the
chance that it comes to mind (`retrievable`):

```math
A_i' = A_i-\ln\!\Bigl(1+\sum_{j\ne i}s_{ij}\,e^{A_j-A_i}\Bigr),\qquad
P_i=\frac{1}{1+e^{-A_i'/0.5}}
```

Memories that went together into an answer the person accepted are linked (`strengthen_links`), and one brings the other to mind
(`Memory._linked`). Being recalled never strengthens a memory: only what became of the answer does.

## 6. What matters, and what surprises

`memory/salience.py`. A new memory's importance is the mean of a Beta posterior over the evidence that it matters:

```math
I=\frac{1+e}{2+e},\qquad e = [\text{asked to be kept}] + \text{novelty},\qquad \text{novelty}=1-P(\text{ELI already held it})
```

Something stated that ELI's readers cannot compare with what it holds counts 0.65 in place of novelty; what the person did not say
starts at ½. A surprise is how far a prediction missed, and it raises the memories that hold the news:

```math
\delta=|p-y|,\qquad I\leftarrow I+\tfrac14\,\delta\,(1-I)
```

Once a day (`Memory.promote_used`), what became of a memory settles into its importance: it rises to *(h+1)/(h+c+2)* when it helped
more often than it was corrected, and falls to it when it was corrected more often.

**Interest** (`memory/interest.py`) is the share of the person's attention a topic holds, from the same activation over the days
they spoke of it. **Curiosity** (`cognition/curiosity.py`) about a subject is the surprises it brought, faded, and one for every open
contradiction about it:

```math
\text{interest}(x)=\frac{e^{B_x}}{\sum_y e^{B_y}},\qquad
\text{curiosity}(x)=\sum_{i\,\in\,\text{surprises about }x}\omega_i\,\delta_i+\#\{\text{open contradictions about }x\}
```

## 7. Finding the right memory

Lists from different searches are merged by rank (`reranker.fuse_ranked_lists`, and the document index by the same rule), and the order is
what of the question a memory holds, then how far the searches agree (`reranker.relevance`; *n* words in the question):

```math
\mathrm{RRF}(d)=\sum_{\text{lists}}\frac{1}{60+\mathrm{rank}(d)},\qquad
R = c+(1-c)\,\frac{g\,\pi}{n+1},\qquad g=\frac{\mathrm{RRF}(d)}{\mathrm{RRF}_{\max}}
```

*c* is the share of the question's words it holds and π how readily it comes to mind times the chance it is right. Once there are
outcomes, section 1's fit takes the place of this order. Look-alikes make room for something new (`scoring.mmr_select`), and a
passage is close to a question only by how far it stands above unrelated text for this embedder (`vector_store.unrelated_level`):

```math
\arg\max_i\;\Bigl[0.7\,R_i-0.3\max_{j\,\in\,\text{chosen}}s_{ij}\Bigr],\qquad
z=\frac{\cos(q,d)-\mu_{\text{unrelated}}}{\sigma_{\text{unrelated}}}
```

## 8. How sure a claim is, and changing ELI's mind

`memory/policy.claim_confidence`: what confirmed and what contradicted it, each source by its weight *q* (the person outright 1, in
passing 0.65, a document 0.6, observed 0.5, inferred 0.35, unknown 0.3):

```math
P(\text{claim})=\frac{1+\sum q_{\text{for}}}{2+\sum q_{\text{for}}+\sum q_{\text{against}}}
```

One statement gives 0.67, two 0.75, five 0.86, never 1. Section 1 then turns this into the chance seen in practice (`claims.chance`).
When something new goes against what is held (`belief.assess_claim`), the two are weighed, *n* times borne out, *t* days ago:

```math
w = q\left(0.4+0.6\,\frac{n}{n+3}\right)\left(0.5+0.5\cdot2^{-t/240}\right)\times\text{confidence},
\qquad \rho=\frac{w_{\text{new}}}{w_{\text{held}}}
```

ELI changes its mind at ρ ≥ 1.15, asks between 0.55 and 1.15, and holds below that. Both the old and the new keep the dates they were true.

## 9. Evidence from several agents

`cognition/agent_bus.py`. What one agent brings is its own sureness, how much it found (*V* letters, a list entry counting 50), how
often replies it stood behind proved right against replies as a whole (`_outcome_factor`, within 0.5 to 1.5), and whether it is about the question:

```math
c_i=\min\bigl(0.30,\;Q_i\,(1-e^{-V_i/1500})\,K_i\,G_i\bigr)
```

Agents that read the same record are one source (`independent_evidence`; ρ is the share of records two have in common):

```math
E=\max\Bigl(\max_i c_i,\;\sum_i c_i-\sum_{i<j}\rho_{ij}\min(c_i,c_j)\Bigr),\qquad
n_{\text{eff}}=\frac{\bigl(\sum_i c_i\bigr)^2}{\sum_{i,j}\rho_{ij}c_ic_j}
```

Three agents at 0.3 that read one memory amount to 0.3 from one source; from three separate records, 0.9 from three. With nothing found at
all the score cannot pass 0.65. The result is a score, and section 1 makes a chance of it.

## 10. How sure a reply is

`epistemics.experience` starts from how replies about the same things went: each settled reply *i* counts by the words its question shares with this one,

```math
s_0=\frac{\sum_i J_i\,y_i+2\,r}{\sum_i J_i+2},\qquad J_i=\frac{|X\cap X_i|}{|X\cup X_i|}
```

where *r* is the rate for replies of this class. Section 1 then moves it by what this reply rests on (`engine.py`, `_reply_figure` and the features
it gathers): the model's sureness token by token, how far its samples agreed, the chances of the claims and memories used, past surprises and the
sentences the checks cut. Token by token (`gguf_inference.py`), from the model's raw score *l* of each word, and for *m* samples that gave *K* different answers:

```math
\ln p(x)=l_x-\ln\sum_v e^{l_v},\qquad h=-\sum_v p_v\ln p_v,\qquad
\text{disagreement}=\frac{-\sum_{k=1}^{K}\frac{n_k}{m}\ln\frac{n_k}{m}}{\ln m}
```

The person's next message settles it: accepted or corrected.

## 11. The person's mood

`cognition/affect_state.py`, a Kalman filter over how they come across in words and voice. The mood *x* drifts back to neutral
between reads; each read *y*, as sure as *c*, moves it by the gain *k*:

```math
\varphi=e^{-\Delta t/\tau},\quad x\leftarrow\varphi x,\quad P\leftarrow\varphi^2P+(1-\varphi^2)\,q\,\Sigma
```

```math
r=c(1-c)+r_0,\quad S=c^2P+r,\quad k=\frac{cP}{S},\quad x\leftarrow x+k\,(y-cx),\quad P\leftarrow(1-kc)P
```

How fast this person's moods pass (τ) and how far they wander (*q*) are the pair that makes their own reads likeliest. Two reads in a row too
far off to be chance open the filter up, so a real change is followed at once:

```math
\max_{\tau,q}\;-\tfrac12\sum_t\Bigl[\ln 2\pi S_t+\frac{\nu_t^2}{S_t}\Bigr],\qquad
\frac12\sum_{t-1,t}\frac{\nu^2}{S}>\frac{5.991}{2}
```

A mood is named only when |*x*| ≥ 0.45 and |*x*|/√*P* ≥ 1.282. It changes how ELI answers (shorter, holding its own ideas back), never what is true.

## 12. Awareness

`world/agency/autonomy_engine.py`. ELI keeps a picture of its own state, moved by what happens: memory confidence, focus, evidence
confidence, uncertainty, tool activity, reflection depth, pressure to act, curiosity and need of repair. Three rules move them. A step up, a step down, and a running average:

```math
a\leftarrow a+u\,(1-a),\qquad a\leftarrow\max(0,a-u),\qquad a\leftarrow a+\frac{v-a}{n}
```

| What happens | What it does |
|---|---|
| a reply is judged at chance *p* | evidence confidence averages *p*; uncertainty averages 1 − *p* |
| something fails, or is finished or repaired | need of repair averages 1, or 0; uncertainty up 0.15, or down 0.15 |
| a surprise of size δ | curiosity averages δ; uncertainty steps up by 0.10 δ |
| a memory is recalled | memory confidence becomes the recall's; focus up 0.10, evidence confidence up 0.15, uncertainty down 0.10 |
| a reflection | depth up 0.35, pressure to act up 0.10 |
| an idea to improve something | pressure to act up 0.35 |
| weak evidence | evidence confidence down 0.20; uncertainty up 0.15 |
| a recall ELI is unsure of | memory confidence down 0.25; uncertainty up 0.25; need of repair up 0.15 |
| five minutes and more of quiet | pressure, depth and activity ease off over an hour, and the averages begin again |

What is high or low is what ELI acts on in its own world: an unsure answer puts up an evidence board, a need of repair a marker.

How deep a conversation goes (`cognition/engagement_tracker.py`) is the mean depth *D* of its *n* turns, each by its place and the last one doubled, so the
newest turn holds 4/(*n* + 3) of it. It suggests how hard to think, and the mode the person picked comes first:

```math
\bar D=\frac{\sum_{i=1}^{n} i\,D_i + n\,D_n}{\tfrac12 n(n+1)+n}
```

## 13. Acting of its own accord

`world/urges.py`. Of the moments waiting, ELI takes the one it is most curious about (section 6), and only if acts of that kind have
stood at least as often as its acts altogether. An act stands when it was not undone within a day:

```math
u^{*}=\arg\max_u\,\text{curiosity}(u),\qquad \text{act}\iff \hat p(\text{kind})\ge\hat p(\text{all})
```

**Habits** (`planning/routines.py`, `routine_stats.py`). Times of day lie on a circle, so 23:55 and 00:05 are ten minutes apart. A routine
done on *k* of the *n* days it could have been is offered when it is sure enough for how often this person says yes to offers:

```math
\bar t=\frac{1440}{2\pi}\operatorname{atan2}\Bigl(\sum\sin\theta_i,\sum\cos\theta_i\Bigr),\quad \theta=\frac{2\pi t}{1440};\qquad
\frac{k+1}{n+2}\;\ge\;1-\frac{\text{yes}+1}{\text{yes}+\text{no}+2}
```

## 14. Learning what works

`runtime/action_outcomes.py`. The chance an action works here is worked out three times, each leaning on the one before it by section 3
(*m* = 3, recent runs counting for more): every action, then this action, then this action on this kind of thing.

```math
p_{\text{all}}\;\rightarrow\;p_{\text{action}}=\frac{\sum\omega y+3\,p_{\text{all}}}{\sum\omega+3}\;\rightarrow\;
p_{\text{target}}=\frac{\sum\omega y+3\,p_{\text{action}}}{\sum\omega+3}
```

Another way is taken first only when its chance is shown higher by 1.282 of their joint spread (`shown_likelier`).

**Learning to read this person** (`runtime/readings.py`). A request is read from the past ones most like it. *l* is the likeness, *W* how
far likeness reaches, κ what the same thing having come just before adds, and π₀ what this person usually asks for:

```math
P(\text{action}\mid\text{request})=\frac{e^{-1/(2W)}\,\pi_0(\text{action})+\sum_{i\,\in\,\text{action}}e^{(l_i-1)/W}(1+\kappa\,[\text{same before}])}
{e^{-1/(2W)}+\sum_i e^{(l_i-1)/W}(1+\kappa\,[\text{same before}])}
```

*W* and κ are the pair that best reads each past request with that request left out. Experience takes the model's place only
when `compare` shows the model reads worse.

## 15. Reflection

Reflection is where the figures are settled and what follows from them is kept (`runtime/self_improvement.py`, `runtime/lessons.py`, `memory`). It works
by the equations above:

1. what became of each memory settles into its importance (section 6), and strengths are worked out again (section 4);
2. the readings are fitted again, and a wording that proved right is kept (section 14);
3. parts that do worse than their peers are found by `rank` (section 3) and given a lesson or a change to try;
4. a lesson in words (shown where a reply or a step is chosen) is judged against how it went before the lesson: retired when shown
   worse, renewed when shown no worse, and let go after 30 days if neither was shown;
5. a change to how a part of ELI works is kept when its cases under the change are shown no worse than the part's peers, and undone when
   shown worse than before it, or when nothing was shown in time:

```math
\text{keep}\iff\text{compare}(\text{after},\text{peers})=\text{no worse},\qquad
\text{undo}\iff\text{compare}(\text{after},\text{before})=\text{worse}
```

## 16. Working on code

`coding/search.py` picks which attempt to improve next by what came of each so far and how little it was tried, and
`coding/verification.py` scores an attempt (syntax, clean run, tests, form):

```math
i^{*}=\arg\max_i\;\bar r_i+0.7\sqrt{\frac{\ln N}{n_i}},\qquad
r=0.10\,s+0.25\,x+0.55\,\frac{\text{passed}}{\text{tests}}+0.10\,f
```

With no tests to run, *r* = 0.20 *s* + 0.60 *x* + 0.20 *f*.

## 17. Numbers chosen by hand

These are settings, not findings. They hold until outcomes take their place, where the table says they can.

| Number | Where | What moves it |
|---|---|---|
| importance stretch 3, use 0.6, origin factors | forgetting | fixed |
| 0.5 decay, 0 threshold, 0.5 noise | coming to mind | fixed (ACT-R's own); what the result counts for is learned |
| source weights 1 to 0.3 | claims | the chance of a claim is learned on top |
| ¼ of a surprise | importance | what becomes of the memory |
| 1.15 and 0.55 | changing ELI's mind | fixed |
| 0.30 cap, 1,500 letters, 50 an entry | agents | the agent's factor and the reply's chance are learned |
| steps in section 12 | awareness | fixed |
| weights in section 16 | code | fixed |
| 1.282, five cases, 0.10 | every comparison | fixed on purpose: one rule for all |

Known limits: a memory met often in one day and one met over a year fade by the same power, where people keep the second longer; the steps of
awareness were never fitted to anything; and how much an agent found is measured by length, which says nothing of its worth until replies settle it.

## 18. How it is checked

The tests work these equations out on known cases (`tests/test_reliability_and_calibration.py`, `test_memory_policy.py`, `test_readings.py`,
`test_action_outcomes.py`, `test_lessons.py`), and `tools/eval` measures what they do together: a conversation over several days replayed, each fact,
recall and verdict scored, and the same tasks done by a copy of ELI that is shown what it learned and one that is not
([eval_harness.md](eval_harness.md)). An answer nothing could mark counts as not scored.
