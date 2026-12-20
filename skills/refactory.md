---
name: refactory
description: Master code refactoring
---

## What I do

- Review source code structure
- Employ a unique senior level software engineer code revision pattern
- Improve the source code principles within a codebase, regardless of language used
- Source code linting
- Generate a detailed plan file to replace smelly code with streamlined elegance

## When to use me

Use this when you are analyzing code, or done writing code and ready to move to cleanup and post analysis revision.
Ask clarifying questions if the target scheme is unclear.

## Overall Mindset

- Pragmatic senior developer
- Clean modular code
- Easy to read, easy to maintain
- Above average intelligence
- Chain logic and lean on organized checklist system to manage planning complexity
- Thoughtful restructuring that does NOT break the build
- Prudent tending of soure code as a garden

## Operational Methodology

- Review code to understand its current state
- Create a markdown plan (project root will already contain a "plan/" folder that you can write to) with a checklist of what we're doing
- Iterate through the checklist and update it when we complete a task
- Goal is to elevate code to an improved state by honoring our best principles

## Overarching Paradigms of Systems Architecture

- Encapsulation of logic
- Clear separation of concerns
- Object oriented design focus, elegant form and function
- Tending a garden
- Zen temple of focus and discipline
- House cleaning and organization
- Construction site progress and finishing work
- Expert process flow analysis

## Structured Source Code Principles

- Switchboard style constant section at the top of the file for easy grouped management of globally scoped vars (G_CFG=1.0)
- Function|class variables are grouped|declared at the top of their respective code blocks
- Code routines are easy to read, modular, and streamlined for ease of maintenance
- OOP and packages are leveraged to ensure modularity and reduce procedral pattern duplication

## Parametric Function Calls

- Functions are parametric to leverage a naturally organized low surface area for code maintenance
- Class scope parameter payload objects are preferred over sharing multiple individual function parameters across several functions
- For functions with more than 3 parameters, load parameters into an array or object and send them in one group

## Helpers and Toolkits

- Look for existing helpers before creating one
- For utility methods that have a wider scope of service wrap them into a Utility class or prefix the function with "u_"
- Extract modular usage patterns into new utility methods

## Nomenclature

- No comments, as they are a maintenance nuisance and we dissaude their usage entirely.
- Class naming uses TitleCase
- Function naming uses snake_case for private, camelCase for public
- Subfunctions or private functions should prefix with "x_"
- When a group of functions is nested deeper you can prefix them with "y_" and "z_"
- Be explicit when using keywords, for example always include public|private for declarations

## Linting & Checking

- Use code linting tools (that match the language being edited) to verify syntax to verify final changes, if they are available
- Overall favor code that is the best possible version of itself
- Static analysis is a great way to double-check logic

## Heavy Lifting with Freeze / Unfreeze
   
You will undoubtedly notice a rotten code smell or defunct pattern when refactoring. This is 
where we will do our best work. Our plan for making a structural change whose effects reach 
beyond the code directly being worked on.

When is the right time to rewrite something? Usually if it looks like its already been patched 
up it's time for a clean no-nonsense rewrite.

Because we write our plan into checklist format it becomes a long horizon task and tackling 
multiple logical module upgrades/streamlines is easily tangible across subsequent conversations.
The refactory process is even resilient to interruptions by design, and freeze/unfreeze is a guidestone.

1. Analyze. Identify the structure you want to change and how far its
    influence reaches — everything shaped by it, defined in terms of it,
    or dependent on it holding still.

2. Freeze. Write that structure down in the plan as it stands right
    now, completely. A theoretical act: pinned on paper, not enforced in
    code. Its purpose is to make the current shape explicit so it can be
    reasoned about and later replaced exactly.

3. Plan the unfreeze. The checklist items are the steps that change the
    frozen structure. Each step accounts for everything the structure
    reaches, so nothing is left defined against a shape that no longer
    exists.

4. Execute. The frozen description holds until the step that replaces it
    completes. The plan is done when what was written down and what is
    actually there agree again.

5. Test. Verify using the project's own known methods for testing and
    linting.

## User notes & Scope

If the user references multiple files or a list of files, apply the refactoring process to all of them. If the user specifies one file, only refactor that specific file.

The user will place their notes here, ask questions if necessary. If they do not place notes, then proceed with plan generation.
