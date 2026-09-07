import torch
import numpy as np
import pandas as pd

# -----------------------------
# 1) Generate toy data
# -----------------------------
X = np.random.randn(200, 2)  # random 2D points
y = (X[:, 0] * X[:, 1] > 0).astype(np.int64)  # label is 1 if product > 0 else 0

X = pd.DataFrame(X, columns=["x1", "x2"])
y = pd.Series(y)

# Convert data to torch tensor
X_tensor = torch.tensor(X.values, dtype=torch.float32)
y_tensor = torch.tensor(y.values, dtype=torch.long)


# Validation data
X_val = np.random.randn(50, 2)
y_val = (X_val[:, 0] * X_val[:, 1] > 0).astype(np.int64)

X_val = pd.DataFrame(X_val, columns=["x1", "x2"])
y_val = pd.Series(y_val)

X_val_tensor = torch.tensor(X_val.values, dtype=torch.float32)


# -----------------------------
# 2) Initialize parameters
# -----------------------------
net_coef = {
    "W1": torch.randn(2, 8) * 0.1,              # 2D input -> 8 neurons in 1st layer
    "b1": torch.zeros(8),                       # 8 neurons in 1st layer
    "W2": torch.randn(8, 2) * 0.1,              # 8 neurons in 1st -> 2 neurons in 2nd
    "b2": torch.zeros(2)                        # 2 neurons in 2nd (we have binary classification thus probability of "a" and "b")
}
for k in net_coef:
    net_coef[k] = net_coef[k].requires_grad_()              # enable gradient tracking


# -----------------------------
# 3) Training loop
# -----------------------------
optimizer = torch.optim.SGD(net_coef.values(), lr=0.1)              # set up optimizer and link it to net_coef   

for epoch in range(100):

    # Hidden layer: X * W1 + b1
    z1 = torch.matmul(X_tensor, net_coef["W1"]) + net_coef["b1"]    # matrix multiplication 200x2 * 2x8 .. 2D -> 8D

    # ReLU activation
    h1 = torch.maximum(z1, torch.tensor(0.0))

    # Output layer: h1 * W2 + b2
    logits = torch.matmul(h1, net_coef["W2"]) + net_coef["b2"]

    # Cross-entropy loss .. here applied in logarithmical form, other option: torch.softmax -> realy returns probability
    log_probs = torch.log_softmax(logits, dim=1)                        # logit softmax combined for both neurons in 2nd -> probability of "a" and "b"
    loss = -log_probs[torch.arange(len(y_tensor)), y_tensor].mean()     # average log-probability of correct answer (correct class)

    # Backpropagation
    optimizer.zero_grad()                               # clear gradient from previous step
    loss.backward()                                     # calculate gradient from this epoch
    optimizer.step()                                    # update net_coef

    # Print progress
    if epoch % 10 == 0:
        print(f"Epoch {epoch}, Loss {loss.item():.4f}")


# -----------------------------
# 4) Evaluation
# -----------------------------
l1 = torch.maximum(torch.matmul(X_val_tensor, net_coef["W1"]) + net_coef["b1"], torch.tensor(0.0))
logits_val = torch.matmul(l1,net_coef["W2"]) + net_coef["b2"]
preds = torch.argmax(logits_val, dim=1).numpy()
acc = (preds == y_val.values).mean()
print("Validation accuracy:", acc)


# -----------------------------
# 5) Prediction on new samples
# -----------------------------
X_new = pd.DataFrame([[1.0, 1.0], [-1.0, 1.0]], columns=["x1", "x2"])

X_new_tensor = torch.tensor(X_new.values, dtype=torch.float32)
lnew = torch.maximum(torch.matmul(X_new_tensor, net_coef["W1"]) + net_coef["b1"], torch.tensor(0.0))
logits_new = torch.matmul(lnew, net_coef["W2"]) + net_coef["b2"]
preds_new = torch.argmax(logits_new, dim=1).numpy()
print("Predictions:", preds_new)




