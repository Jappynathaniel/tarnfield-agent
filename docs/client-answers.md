# Client answers (Dana Whitfield, Tarnfield Commercial Insurance)

Recorded 30 Dec 2026. Four of five question slots used; one held in reserve.

## Q1 · First response
> For a complete submission, success means the broker gets a first response the same day. I don't have a set definition of what that response should contain. To start with, a person should approve anything that goes to a broker.

Our proposal (accepted in Q4): a first response is one of four types: need information, decline, moving to quote, referred. A person approves each.

## Q2 · Rules, inputs, policy system
> Our appetite guide covers industries, building types and states; write your own version for the demo. Underwriters quote up to $10 million insured value, seniors $50 million, and the Chief Underwriting Officer above that. Exceptions are referred. We get PDFs, Excel and some scans, most often missing claims history or building details. The policy system's API creates and reads records.

## Q3 · Audit, pricing, agent
> Auditors ask what information we had and why we decided. Pricing is out of scope; other teams and systems handle it. A person should approve anything sent to brokers at first. [...] I don't have answers on retention, AI or data-location rules, underwriters' top three checks, property versus GL, or competing brokers.

## Q4 · Our defaults
> Never sending or deciding fits our concern that a person approves anything sent to brokers. Your underwriter view seems reasonable, though they'd also like to see the policy start date and the broker. I can't confirm the retention period, region, pinned models, property first with GL referred, or the broker rule, so please present those as your assumptions.

## Assumptions (not confirmed by the client)
| Item | Assumption |
|---|---|
| Retention | Records kept 7 years (config) |
| Data and AI | One data region; pinned model versions; provider set to no retention or training; personal data masked in logs |
| Lines | Property in full; general liability captured and always referred |
| Competing brokers | First broker with a complete submission holds it; later brokers get a notice; conflicts go to the assistant |
| Volume and team | About 150 submissions a week; 3 assistants, 4 underwriters, 1 senior, the Chief Underwriting Officer |
| Broker replies | Arrive in the same email thread (simulated by upload) |
| Chase cadence | Reminder drafted after 2 working days without a reply |
| Appetite guide | Written by us (`rules/appetite.yaml`) |
