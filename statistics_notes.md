# Statistics 101 — Lecture Notes (sample)

## 1. Probability basics
Probability measures how likely an event is, from 0 (impossible) to 1 (certain). For equally likely outcomes, P(A) = favourable outcomes / total outcomes. The complement rule says P(not A) = 1 − P(A). Two events are independent when one does not change the chance of the other; then P(A and B) = P(A) × P(B).

## 2. Distributions
A distribution shows how often each value occurs. The normal distribution is bell-shaped and symmetric: about 68% of values fall within one standard deviation of the mean, about 95% within two, and about 99.7% within three. The binomial distribution counts successes in a fixed number of independent yes/no trials with the same probability of success.

## 3. Sampling and the central limit theorem
We rarely measure a whole population, so we take a sample. The central limit theorem says that the average of many random samples is approximately normally distributed, even when the population is not, as long as the sample size is large enough (a common rule of thumb is 30 or more). The standard error of the mean is the standard deviation divided by the square root of the sample size.

## 4. Hypothesis testing
A hypothesis test asks whether the data give enough evidence against a starting assumption. The null hypothesis (H0) usually says "no effect" or "no difference". The alternative hypothesis (H1) says there is an effect. The p-value is the probability of seeing results at least as extreme as ours if the null hypothesis were true. If the p-value is below the significance level (often 0.05), we reject the null hypothesis. A Type I error is rejecting a true null hypothesis (a false positive). A Type II error is failing to reject a false null hypothesis (a false negative). Statistical significance does not mean the effect is large or important.

## 5. t-tests
A one-sample t-test compares a sample mean with a known value. A two-sample t-test compares the means of two independent groups. A paired t-test compares two measurements on the same subjects, such as before and after a training course.

## 6. Correlation and regression
Correlation (r) measures the strength and direction of a straight-line relationship, from −1 to +1. Correlation does not prove causation. Simple linear regression fits the line y = a + bx, where b is the slope: the expected change in y for a one-unit change in x. R-squared is the share of the variation in y explained by the model.

## 7. ANOVA
Analysis of variance (ANOVA) tests whether the means of three or more groups differ. It compares the variation between groups with the variation within groups using the F statistic. A significant ANOVA says at least one mean differs; post-hoc tests (such as Tukey's) show which ones.
