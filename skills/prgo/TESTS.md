# Writing the tests of a change

Work in thin slices: **one test that fails, the code that makes it pass, then the next.** Never all the
tests first: tests written in bulk check what you imagined, not what the code does.

**See it fail first.** A test that never failed proves nothing. Check that it fails for the reason you
expect, not for a typo.

**Test what a user of the code sees**, through its public interface: a page, an endpoint, a command, a
public function. The spec's acceptance criteria say which behaviour matters. Nobody is there to agree the
places with you, so take the outermost ones the project already tests at.

**Extend before you add.** When a test already builds the situation you need, add to it. Follow the
project's own way of building data, naming and grouping.

Avoid:

- **tests of the inside**: mocking your own modules, testing private functions, looking in the database
  when the interface can tell you. The sign: the test breaks when you restructure and nothing changed for
  the user;
- **tests that agree with themselves**: the expected value worked out the way the code works it out. Take
  it from the spec, or from an example calculated by hand;
- **mocks of what you own.** Mock only what is outside the system: a payment service, the clock, the
  network.

Restructure once the tests are green, never while one is red.
