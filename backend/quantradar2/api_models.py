from datetime import date
from pydantic import BaseModel, Field, model_validator

class StrategyInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    source:str=Field(max_length=500000)

class StudyInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    question:str=Field(min_length=1,max_length=10000)
    hypothesis:str=Field(min_length=1,max_length=10000)
    revision_id:str=Field(pattern=r'^[0-9a-f]{32}$')
    run_config:dict

class ExperimentInput(BaseModel):
    label:str=Field(min_length=1,max_length=200)
    reason:str=Field(min_length=1,max_length=10000)
    parameters:dict=Field(default_factory=dict)
    submission_key:str=Field(min_length=1,max_length=200)

class NoteInput(BaseModel):
    conclusion:str=Field(min_length=1,max_length=20000)
    next_step:str=Field(default='',max_length=20000)
    experiment_ids:list[str]=Field(default_factory=list,max_length=100)
    author:str=Field(default='human',pattern=r'^(human|hermes)$')

class ResearchJobInput(BaseModel):
    kind:str=Field(default='analysis',pattern=r'^(analysis|auto)$')
    max_experiments:int=Field(default=3,ge=1,le=10)
    max_seconds:int=Field(default=1800,ge=30,le=7200)
    allowed_parameters:dict=Field(default_factory=lambda:{'allocation':[.99,.9,.8,.7,.5]})
    criteria:dict=Field(default_factory=dict)
    submission_key:str=Field(min_length=1,max_length=200)

class StudyTextInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    question:str=Field(min_length=1,max_length=10000)
    hypothesis:str=Field(min_length=1,max_length=10000)

class PatternSessionInput(BaseModel):
    config:dict=Field(default_factory=dict)
    submission_key:str=Field(min_length=1,max_length=200)

class AttachRunInput(BaseModel):
    run_id:str=Field(pattern=r'^[0-9a-f]{32}$')

class RunInput(BaseModel):
    revision_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    start_date:date
    end_date:date
    frequency:str=Field(default="day",pattern=r"^(day|minute)$")
    execution_model:str=Field(default='native',pattern=r'^(native|daily_open_approximation)$')
    initial_cash:float=Field(default=500000,gt=0,le=1e12,allow_inf_nan=False)
    benchmark:str|None=Field(default="000300.XSHG",max_length=50)
    extras:dict=Field(default_factory=dict)
    data_mode:str=Field(default="prepared",pattern=r"^(auto|live|record|prepared)$")
    data_requirements:dict|None=None
    research_requirements:list[str]=Field(default_factory=list,max_length=20)
    refresh_data:bool=False
    reference_date:date=Field(default_factory=date.today)
    @model_validator(mode="after")
    def dates(self):
        if self.end_date<self.start_date:raise ValueError("End date precedes start date")
        return self

class DataCheckInput(BaseModel):
    securities:list[str]=Field(default_factory=lambda:['600519.XSHG','000001.XSHE','510300.XSHG','000300.XSHG'],min_length=1,max_length=100)
    start_date:date|None=None
    end_date:date|None=None
    scope:str=Field(default='explicit',max_length=100)


