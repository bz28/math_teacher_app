"""Labeled phrasings for question method tags (api/core/method_requirements.py).

One corpus for both taggers: the keyword net's unit tests
(tests/test_method_requirements.py) and the AI classifier's probe. Each
case is (question, {type: phrase}) where phrase is the question's own
wording the tag should carry ("" when any phrase will do). The phrasings
come from the prod bank's real wording (Dec 2026) plus the traps found
while labeling it.
"""

from __future__ import annotations

# (question, expected tags as {type: phrase-substring})
TAGGED: list[tuple[str, dict[str, str]]] = [
    (
        "Without solving, determine whether the system $6x - 2y = 10$, $-3x + y = -5$ "
        "has one solution, no solution, or infinitely many solutions. Justify your answer.",
        {"no_solving": "Without solving", "show_prove": "Justify"},
    ),
    ("Without graphing, decide whether the lines are parallel.", {"no_solving": "Without graphing"}),
    ("Determine by inspection whether $x = 2$ is a solution.", {"no_solving": "by inspection"}),
    ("Without actually multiplying, find the sign of the product.", {"no_solving": "Without actually multiplying"}),
    (
        "Solve the system using the substitution method. $$y = 3x - 4$$ $$2x + y = 6$$",
        {"required_method": "using the substitution method"},
    ),
    ("Solve the system using the elimination method.", {"required_method": "using the elimination method"}),
    ("Solve by elimination: $x + y = 3$, $x - y = 1$.", {"required_method": "by elimination"}),
    ("Solve $x^2 + 6x + 2 = 0$ by completing the square.", {"required_method": "by completing the square"}),
    (
        "Do not use the quadratic formula. Solve $x^2 - 5x + 6 = 0$ by factoring.",
        {"required_method": "by factoring"},
    ),
    (  # checking the solutions is show_prove (Ben, Dec 17)
        "Begin by squaring both sides, then check all solutions.",
        {"required_method": "by squaring both sides", "show_prove": "check all solutions"},
    ),
    ("Solve $\\sqrt{x+3} = x - 3$ by squaring both sides.", {"required_method": "by squaring both sides"}),
    (
        "Determine whether the lines are parallel, perpendicular, or neither. "
        "Justify your answer using slopes.",
        {"required_method": "using slopes", "show_prove": "Justify"},
    ),
    (
        "Determine algebraically whether each function is even, odd, or neither.",
        {"required_method": "algebraically"},
    ),
    (
        "Using the unit circle, find the exact values of $\\cos(4\\pi/3)$ and $\\sin(4\\pi/3)$.",
        {"required_method": "Using the unit circle", "exact_form": "exact"},
    ),
    (
        "Find $\\sin(\\theta)$ using a Pythagorean identity.",
        {"required_method": "using a Pythagorean identity"},
    ),
    (
        "Prove the triangles are congruent using the Hypotenuse-Leg (HL) theorem.",
        {"required_method": "using the Hypotenuse-Leg", "show_prove": "Prove"},
    ),
    (
        "Verify the identity $(\\sec\\theta + \\tan\\theta)(\\sec\\theta - \\tan\\theta) = 1$ "
        "by transforming the left side into the right side.",
        {"required_method": "by transforming the left side", "show_prove": "Verify"},
    ),
    (
        "Use the Pythagorean identity to find $\\cos\\theta$, then find $\\tan\\theta$.",
        {"required_method": "Use the Pythagorean identity"},
    ),
    (
        "Justify each step using parallel line theorems.",
        {"required_method": "using parallel line theorems", "show_prove": "Justify"},
    ),
    (
        "Do not solve. Determine whether the system has one solution, no solution, "
        "or infinitely many solutions.",
        {"no_solving": "Do not solve"},
    ),
    ("Without actually dividing, decide whether $x - 2$ is a factor.", {"no_solving": "Without actually dividing"}),
    ("Rather than solving, decide whether $(x-4)^2 = -9$ has real solutions.", {"no_solving": "Rather than solving"}),
    ("Apply the quadratic formula to solve $2x^2 + 3x - 4 = 0$.", {"required_method": "Apply the quadratic formula"}),
    ("Divide $x^3 - 5x^2 + 8$ by $x - 4$ via synthetic division.", {"required_method": "via synthetic division"}),
    (
        "Prove by mathematical induction that $1 + 3 + \\cdots + (2n - 1) = n^2$.",
        {"required_method": "by mathematical induction", "show_prove": "Prove"},
    ),
    ("What is the diagonal of a square with side 8? Do not round.", {"exact_form": "Do not round"}),
    ("Demonstrate that $\\tan x + \\cot x = \\sec x \\csc x$.", {"show_prove": "Demonstrate that"}),
    ("Give a convincing argument that the product of two odd numbers is odd.", {"show_prove": "argument"}),
    ("Is the relationship linear? Back up your answer with reasoning.", {"show_prove": "Back up your answer"}),
    (
        "Determine whether 85 is an outlier using the 1.5 × IQR rule.",
        {"required_method": "using the 1.5 × IQR rule"},
    ),
    ("Use a counterexample to show the claim is false.", {"required_method": "Use a counterexample"}),
    ("Find all solutions. Give your answers as exact times.", {"exact_form": "exact times"}),
    ("Use the Law of Sines to find $b$.", {"required_method": "Use the Law of Sines"}),
    (
        "Write a two-column proof using triangle congruence (SSS or SAS) and CPCTC.",
        {"required_method": "using triangle congruence", "show_prove": "two-column proof"},
    ),
    ("Find the exact value of $\\sin(30°)$.", {"exact_form": "exact"}),
    ("Evaluate $\\tan(-210°)$ exactly.", {"exact_form": "exactly"}),
    ("Convert $210°$ to radians. Express your answer in terms of $\\pi$.", {"exact_form": "terms of"}),
    ("Find $QS$. Leave answers in simplest radical form.", {"exact_form": "simplest radical form"}),
    ("Find $f(x + 3)$ and simplify completely.", {"exact_form": "simplify"}),
    ("Prove: $\\ell \\parallel m$. Write a two-column proof.", {"show_prove": "Prove"}),
    ("Show that $(x+1)^2 - (x-1)^2 = 4x$.", {"show_prove": "Show that"}),
    ("Find $x$. Then verify that the three angles sum to $180°$.", {"show_prove": "verify"}),
    ("Write a paragraph proof that the base angles are congruent.", {"show_prove": "proof"}),
    (  # filling in a proof is its format, not a method
        "Complete the two-column proof by filling in each blank Statement and Reason.",
        {"show_prove": "Complete the two-column proof"},
    ),
]

# Wording that is NOT a restriction the tags cover.
UNTAGGED: list[str] = [
    "Solve the system by graphing. Identify the solution as an ordered pair.",  # requires_drawing
    "Solve $3x + 4 = 19$.",
    "Simplify: $(2x^{3}y^{-2})^{4}$",  # simplifying IS the task
    "Simplify completely: $\\dfrac{(3x^{2}y^{-1})^{3}}{9x}$",
    "Rewrite $\\dfrac{1}{x^{-5}y^{3}}$ using only positive exponents.",
    "Two parallel lines are cut by a transversal. One angle measures $(3x + 12)°$. Find $x$.",
    "Lines $a \\parallel b$ are cut by two transversals, forming a triangle between them.",
    "How many planes are determined by three non-collinear points?",
    "State the domain and range of $f(x)$ using interval notation.",
    "Answer each part using complete sentences.",
    "Using your value of $x$, find $m\\angle AED$.",
    "Solve the system using any algebraic method. State which method you chose and why.",
    "State whether the triangles can be proved congruent by SSS, SAS, or neither.",
    "Without a calculator, determine the sign of $\\sin 210°$.",  # no calculator tag
    "Without using a calculator, find $\\sqrt{49}$.",
    "Two cards are drawn without replacement. Find the probability both are hearts.",
    "Write $0.75$ as a fraction.",  # the fraction IS the task
    # the question's own function, equation, values, or figure (cold review, PR #1128)
    "The height of a ball is modeled by the function $h(t) = -16t^2 + 64t$. Find the maximum height.",
    "The population is given by the equation $P = 200e^{0.03t}$. Find $P(10)$.",
    "A line is represented by the equation $y = 2x + 3$. Find its slope.",
    "Use pi = 3.14 to find the area of the circle.",
    "Use g = 9.8 m/s^2 to find the time.",
    "Use the equation $y = 2x + 1$ to find $y$ when $x = 4$.",
    "Using the function $f(x) = x^2$, find $f(3)$.",
    "Use the following information to answer the questions.",
    "Use the triangle below to find $x$.",
    "Use the scatter plot to estimate the value at $x = 7$.",
    "Use x to represent the unknown number and write an equation.",
    "Find the probability of getting exactly four heads in six flips.",
    "Use a scientific calculator to evaluate $\\log 7$.",
    "Use technology to find the regression line.",
    # negated methods, story wording, and the question's own data (cold review round 2)
    "Without using the quadratic formula, solve $x^2 - 5x + 6 = 0$.",
    "Do not use L'Hopital's rule. Evaluate the limit.",
    "Sam earns money by mowing lawns. He charges $15 per lawn. How many lawns must he mow to earn $120?",
    "Kim earns $8 per hour by babysitting. How much does she earn in 6 hours?",
    "A school raises funds by selling 200 tickets. How much is raised at $5 each?",
    "Ana saved $5 by using a coupon. What was the original price?",
    "Each term is found by adding 3 to the previous term. Find the 10th term.",
    "The transformation maps $ABC$ to $A'B'C'$ by a rotation of $90°$. Find $A'$.",
    "Use the box plot to find the median.",
    "Use the recipe to find how many cups of flour are needed for 3 batches.",
    "Use the frequency table to find the mean.",
    "Find the value of $x$ without the use of a calculator.",
    "The results show that 30% of students walk. How many of 500 students walk?",
    "The company needs to verify 300 orders per day. How many in a week?",
    "To verify a password, a site checks 4 characters. How many codes are possible?",
    "Instead of computing the mean, find the median of 3, 8, 5, 10.",
    # story verbs, earlier answers, formats, everyday "exactly", questions (cold review round 3)
    "How much flour does she use in each batch?",
    "A farmer will use fencing to enclose a rectangular pen.",
    "The factory will employ more workers next year. How many will it have?",
    "Which method would you use for this problem?",
    "Find the slope and use it to write the equation of the line.",
    "Find the perimeter using inches.",
    "Write the equation of the line. Use slope-intercept form.",
    "Use the map to find the angle between the two roads.",
    "Use the circle graph to find the percent who walk.",
    "Use the circle to find the circumference.",
    "Determine how much money Sam earns by mowing 5 lawns.",
    "Find the balance in the account by graduation.",
    "Can she save $500 without working overtime?",
    "The bus costs exactly $5. How much do 4 rides cost?",
    "Find exactly when the ball hits the ground.",
    "Find the number of hands that contain exactly 3 aces.",
    "Is it possible to prove the statement? Explain.",
    "Reduce 6/8 to lowest terms.",
    "Write the expression in simplest form.",
    "Which property would you use to justify step 3?",
    # participle stories, narrated methods, given data, free choices, rounding (round 4)
    "Find the profit earned by selling 40 shirts at $12 each.",
    "Find the number of calories burned by running 3 miles.",
    "Maya solved $x^2 - 4x = 5$ using the quadratic formula. Identify and correct her mistake.",
    "Use the given ratio to find the number of girls.",
    "Use the formula from part (b) to find the area.",
    "Use the ratio 3:5 to find the missing length.",
    "Use the inequality to find the maximum number of tickets.",
    "Use a method of your choice to solve the system.",
    "Solve the system using substitution or elimination. State which method you used.",
    "Decide whether enough information is given to prove the triangles are congruent.",
    "Do not round intermediate values. Round your final answer to the nearest tenth.",
    "Do not round until the final step. Find the balance after 5 years.",
    # the four definitions Ben confirmed (Dec 2026)
    "Find the slope of the line. Explain your reasoning.",  # "explain" alone is not show/prove
    "Simplify: $\\dfrac{6x^2}{9x}$",  # simplifying is the whole task
    "Find the probability; leave your answer as a fraction.",  # an answer format
    "Write your answer as a fraction.",
    "Round your answer to the nearest tenth.",
    "Find the hypotenuse. (Hint: use the Pythagorean theorem.)",  # a hint never requires
    "Find $m\\angle B$. Hint: use the Triangle Sum Theorem.",
    "Through any two points there is exactly one line. How many lines pass through $A$ and $B$?",
    "Find $x$. You do not need to justify your answer.",
    "Explain why the contrapositive has the same truth value.",  # "explain" is not a tag
    "Describe, step by step, how you would bisect the segment.",
    "Classify the triangle by its sides.",
    "Round your answer to the nearest tenth.",
    "Solve $x^2 = 9$. (Optional) verify by substituting.",
    "Find $QT$. (*Hint:* First find $RT$ using the Pythagorean theorem.)",
    "Name the postulate you use to conclude the triangles are congruent.",
    "Use $\\pi \\approx 3.14$ to find the area.",
]
