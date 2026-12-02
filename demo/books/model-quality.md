---
title: Measuring Model Quality
authors: AKB Demo Team
year: 2026
language: en
---

## Why we hold out data

A model that has seen an example can simply remember it. Measuring quality on the same examples used for training therefore tells us how good the model is at remembering, not at predicting new cases.

The standard remedy is to split the data before training. The training set is used to fit the parameters. The validation set is used to compare models and to choose hyperparameters such as the learning rate. The test set is touched only at the very end, once, to report an honest estimate of how the final model will behave on data it has never influenced.

Typical splits give 60 to 80 percent of the data to training and divide the rest between validation and test. When the data has a time order, split by time, not at random, so that the model is never evaluated on the past after being trained on the future. Leaking information across the split is the most common reason for results that look excellent and then fail in practice.

## Accuracy and its blind spots

Accuracy is the share of predictions that are correct. It is easy to explain and easy to compute, which is why it is the first metric most people reach for.

Its weakness appears when classes are unbalanced. Suppose only one transaction in a thousand is fraudulent. A model that always answers "not fraud" is right 99.9 percent of the time and is completely useless, because it never finds a single fraud case.

Accuracy also hides the kind of mistakes a model makes. Wrongly flagging a harmless message and missing a dangerous one both count as one error, although their costs may differ by orders of magnitude. Before choosing a metric, ask what each type of error costs in the real situation, and look at the counts of every outcome in a confusion table instead of at a single summary number.

## Precision, recall and the F1 score

For a yes or no decision there are four outcomes: true positives, false positives, true negatives and false negatives. Two ratios built from them answer different questions.

Precision is the share of the cases the model flagged that really were positive. It answers: when the model raises an alarm, how often is it right? Recall is the share of all real positive cases that the model found. It answers: how many of the cases that mattered did we catch?

The two usually pull against each other. Raising the decision threshold makes the model more cautious, so precision tends to rise and recall tends to fall. Lowering it does the opposite. The F1 score combines both into one number using the harmonic mean, which is low whenever either precision or recall is low. Use F1 when you need a single figure, but still report precision and recall separately so the trade-off stays visible.

## Regression errors: MAE, MSE, RMSE

When the model predicts a number, we measure how far the predictions are from the truth. Three summaries are common.

The mean absolute error averages the absolute differences. It is easy to read, because it is expressed in the same units as the target: an MAE of 3 minutes means the typical error is about three minutes. The mean squared error averages the squared differences. It punishes big errors more strongly, which is useful when large misses are especially harmful, but its units are squared and hard to interpret.

The root mean squared error is the square root of the MSE. It brings the value back to the original units while keeping the heavy penalty for large errors. If RMSE is much larger than MAE, a few big errors dominate, and it is worth looking at those examples one by one. Whichever metric you choose, compare it with a trivial baseline such as always predicting the average, so that you know what "good" means.

## Cross-validation

With a small data set a single validation split can be misleading: a lucky or unlucky split changes the score noticeably. Cross-validation reduces that dependence.

In k-fold cross-validation we divide the data into k parts of equal size. We train k times, each time holding out a different part for validation and using the other k minus one parts for training. The k scores are then averaged, and their spread tells us how stable the result is. Common choices are k equal to 5 or 10.

The price is that training happens k times. For large data sets and slow models a single split is usually enough. Remember that every step that learns from data, including scaling the features and selecting variables, must be fitted inside each training fold only. Fitting them on all the data first leaks information from the validation part and makes the estimate too optimistic.
