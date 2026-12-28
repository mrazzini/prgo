# What a Standards review looks for

Beyond the project's own written rules, look for the smells below (from Fowler, *Refactoring*, chapter 3).

- **The project wins.** Where one of its written rules allows something, it is not a finding.
- **A smell is a judgement, never a violation.** It is LOW unless it causes a real problem you can name.
- **Leave out what a linter or a formatter reports.**

| Smell | What it looks like | What helps |
|---|---|---|
| Mysterious name | the name does not say what the thing does or holds | rename it; when no honest name comes, the design is unclear |
| Duplicated code | the same logic in more than one place of the change, or beside its owner | one shared place, called from both |
| Feature envy | a method reaches into another object's data more than its own | move it to the data |
| Data clumps | the same few values always travel together | one type for them |
| Primitive obsession | a text or a number stands in for a concept of the domain | a small type for the concept |
| Repeated switches | the same choice on the same type, again and again | one map or polymorphism |
| Shotgun surgery | one logical change needs small edits in many files | gather what changes together |
| Divergent change | one file is edited for unrelated reasons | split it by reason |
| Speculative generality | options and layers that the spec does not need | delete them |
| Message chains | `a.b().c().d()` that the caller should not know about | one method on the first object |
| Middle man | something that only passes calls on | call the real target |
| Refused bequest | a subclass that ignores most of what it inherits | composition |

Look at the tests of the change with the same care:

- a test that cannot fail, or that repeats the calculation of the code it tests: HIGH;
- a test tied to how the code works inside, which breaks when nothing the user sees has changed: LOW;
- a mock of the thing that is being tested: MEDIUM.
