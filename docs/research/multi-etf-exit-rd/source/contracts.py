# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License. See THIRD_PARTY_NOTICES.md.
"""Adapted from RD-Agent/core/proposal.py at 484776c211e4fbbeef03e0ec00d6bbee7362a4f4.

Hypothesis and ExperimentFeedback preserve upstream fields and bool semantics.
Platform Feedback superclass is removed. Trace is restricted to a single parent
chain and explicit experiment IDs, rather than Qlib experiment/knowledge types.
"""
from dataclasses import dataclass,field


@dataclass
class Hypothesis:
    hypothesis: str
    reason: str
    concise_reason: str = ''
    concise_observation: str = ''
    concise_justification: str = ''
    concise_knowledge: str = ''

    def __str__(self):
        return f'Hypothesis: {self.hypothesis}\nReason: {self.reason}'


@dataclass
class ExperimentFeedback:
    reason: str
    decision: bool
    code_change_summary: str | None = None
    eda_improvement: str | None = None
    exception: str | None = None

    def __bool__(self):
        return self.decision

    def __str__(self):
        res=f'Decision: {self.decision}\nReason: {self.reason}'
        if self.code_change_summary is not None:
            res+='\nCode Change Summary: '+self.code_change_summary
        return res

    @classmethod
    def from_exception(cls,error):
        return cls(decision=False,reason=f'The experiment fails due to {error!s}',exception=str(error))


@dataclass
class Trace:
    hist: list = field(default_factory=list)
    dag_parent: list = field(default_factory=list)

    def record(self,experiment,feedback):
        self.dag_parent.append((len(self.hist)-1,) if self.hist else ())
        self.hist.append((experiment,feedback))

    def get_sota_hypothesis_and_experiment(self):
        for experiment,feedback in self.hist[::-1]:
            if feedback.decision:
                return experiment['hypothesis'],experiment
        return None,None
