---
title: Gradient Descent, Step by Step
authors: AKB Demo Team
year: 2026
language: en
---

## What a loss function measures

A model makes predictions, and training is the process of making those predictions less wrong. To talk about "less wrong" we need a number, and that number is the loss. A loss function takes the model's predictions and the true answers and returns a single value: the larger the value, the worse the model currently is.

For a regression task the usual choice is the mean squared error. For every example we take the difference between the prediction and the true value, square it, and average the squares over the whole data set. Squaring makes every error positive and punishes large mistakes much harder than small ones.

The loss depends on the model's parameters. Change a parameter, and the predictions change, and so does the loss. This is the key idea of the whole book: training means searching for parameter values that make the loss as small as possible. Everything else, including gradients and learning rates, is machinery for performing that search efficiently.

## The gradient and the downhill direction

Imagine the loss as a landscape. Each point on the ground is one choice of parameters, and the height above that point is the loss. We want to reach the lowest valley, but we can only feel the slope under our feet.

The gradient is that slope. For every parameter it tells us how fast the loss grows if we increase that parameter a little. If the derivative with respect to a parameter is positive, increasing the parameter makes things worse, so we should decrease it. If the derivative is negative, we should increase it. The gradient collects all these derivatives into one vector that points uphill.

Gradient descent simply walks the opposite way. One update looks like this: new parameters equal old parameters minus the learning rate times the gradient of the loss. Repeating this update many times moves the parameters step by step toward a minimum, as long as the steps are chosen sensibly.

## The learning rate

The learning rate is the size of each step. It is a hyperparameter: nobody learns it from data, you choose it before training starts. It is probably the most important number you will tune.

If the learning rate is too small, progress is painfully slow. The loss decreases, but you may wait thousands of updates for a result that a better setting reaches in dozens. If the learning rate is too large, a step overshoots the valley and lands higher on the opposite slope. The loss then jumps around or even grows without bound.

A practical habit is to try a few values spread over several orders of magnitude, such as 0.1, 0.01 and 0.001, run a short training for each, and look at the curves. The best value usually sits just below the point where training becomes unstable. Many people also lower the learning rate during training, taking big steps early and careful steps near the end.

## Stochastic and mini-batch updates

Computing the exact gradient requires a pass over the entire data set. With millions of examples that is expensive, and we would make only one small step per pass.

Stochastic gradient descent takes the opposite extreme: it estimates the gradient from a single random example and updates immediately. Each estimate is noisy, but the noise averages out over many updates, and the model improves long before one full pass is finished.

The common compromise is the mini-batch. We shuffle the data, cut it into batches of, say, 32 or 256 examples, and update once per batch. Mini-batches give a smoother signal than single examples and map well onto modern hardware. One full pass over all batches is called an epoch. The noise in the estimate is not only a nuisance: it can help the search escape shallow dead ends.

## Reading a training curve

A training curve plots the loss against the number of updates or epochs. It is the cheapest and most informative diagnostic you have.

A healthy curve falls quickly at first and then flattens. If it is flat from the very beginning, the learning rate may be too small, or the model may have no useful signal to learn from. If it oscillates wildly or rises, the learning rate is probably too large. If it contains sudden spikes, look for a few unusual examples or a batch that is too small.

Always plot the loss on held-out data as well. If the training loss keeps falling while the held-out loss starts rising, the model has begun to memorise its examples instead of learning general rules. That situation is called overfitting, and it is the subject of other chapters. For now remember the rule: a falling training loss alone does not prove that the model is getting better.
