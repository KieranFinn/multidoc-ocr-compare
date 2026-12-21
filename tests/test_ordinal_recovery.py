"""Ordered citation recovery. No sample identifiers, files or comparison values."""
import unittest
from copy import deepcopy

from printed import complete_references as cr
from printed import reference_sequence as seq
from printed import reference_columns as columns
from printed import reference_composite as composite
from printed import reference_numbered_bands as bands
from printed.reference_pages import Flow
from tests.test_printed_witnesses import line, page, trace


def run_of_four(labels=(1,2,3,4),channels=2,offset=72,another=False):
    lines=[];rows=[]
    for j,num in enumerate(labels):
        title="Observations of the "+["north","east","south","west"][0 if another and j==1 else j]+" coast"
        a=f"{num}. East A, North TC. {title}."
        b="Marine Notes 2017;4(1):37-45."
        y=119+32*j
        lines.extend([line(a,y),line(b,y+15,offset)])
        if j==1:continue
        rows.append(dict(raw=a+" "+b,num=num,style="numbered",uid=f"local{2*j}",page=1,
                  title=title,authors=["East A","North TC"],authors_raw="East A, North TC",
                  source="Marine Notes",year="2017",volume="4",issue="1",pages="37-45",
                  confidence=dict(source="layoutx_region")))
    units=[dict(uid=f"local{i}",type="Text",box=t["box"],main_text=t["text"])for i,t in enumerate(lines)]
    pg=page(lines,channels)
    return rows,Flow(1,lambda n:pg,read_units=lambda n:units)


class OrdinalRecovery(unittest.TestCase):
    def test_fill_gap_by_append_without_moving_inputs(self):
        rows,f=run_of_four()
        before=deepcopy(rows)
        b,output,events=cr.choose(rows,f)
        self.assertEqual(before,rows)
        self.assertEqual({3},set(output))
        after=cr.apply(rows,output)
        self.assertEqual(rows,after[:-1])
        self.assertEqual([1,3,4,2],[r["num"]for r in after])
        self.assertEqual("Observations of the east coast",after[-1]["title"])
        self.assertEqual("Marine Notes",after[-1]["source"])
        self.assertTrue(after[-1]["printed_structure"]["appended"])
        self.assertEqual("local2",after[-1]["uid"])
        self.assertFalse(cr.choose(after,f)[1])
        self.assertEqual(b,output)
        self.assertFalse(cr.choose(rows,f,disabled={events[-1]["rule"]})[1])
        b,output,events=cr.choose(rows,f,locked=True)
        self.assertTrue(b)
        self.assertFalse(output)
        self.assertEqual("protected",events[-1]["reason"])

    def test_appended_position_and_provenance_are_mandatory(self):
        rows,f=run_of_four()
        patch=cr.choose(rows,f)[1][3]
        for index,p in [(0,patch),(2,patch),(4,patch),(3,dict(patch,uid=None)),(3,dict(patch,raw=""))]:
            self.assertRaises(ValueError,cr.apply,rows,{index:p})
        self.assertEqual(3,len(rows))

    def test_refuse_weak_or_disconnected_runs(self):
        for kw in (dict(labels=[1,6,8,9]),dict(channels=0),dict(channels=1),dict(offset=52)):
            rows,f=run_of_four(**kw)
            self.assertFalse(seq.route(f,rows)[1],kw)
        rows,f=run_of_four()
        f.read_units=None
        self.assertFalse(seq.route(f,rows)[1])
        self.assertFalse(seq.route(f,rows[:2])[1])

    def test_identical_works_must_have_separate_printed_numbers(self):
        rows,f=run_of_four(another=True)
        rule,record,proof=seq.route(f,rows)[1][0]
        self.assertEqual(rule,seq.NAMES[16])
        self.assertEqual([1],proof["reprinted_as"])
        self.assertEqual(2,record["num"])
        rows,f=run_of_four(labels=(1,1,2,3),another=True)
        self.assertFalse(seq.route(f,rows)[1])

    def test_issue_year_and_long_locator_belong_to_imprint(self):
        raw="East AM, North TZ. Networks in 2007 and 2010. Marine Science 2018;21 Suppl 1:S12-13."
        cert={}
        t=bands._split(trace([]),1,raw,raw,cert)
        self.assertEqual(("Networks in 2007 and 2010","2018","21","Suppl 1","S12-13"),
                         tuple(t[k]for k in ("title","year","volume","issue","pages")))
        self.assertFalse(bands._coherent(dict(doi="10.1234/other",year="1991"),t,cert))
        self.assertFalse(bands._coherent(dict(volume="92"),t,cert))
        self.assertFalse(bands._coherent(dict(issue="4"),t,cert))

    def test_cross_page_requires_running_head_and_hanging_indent(self):
        top=[line("Rivers A (2011). Night studies.",591),line("Journal of Water,",608,74)]
        rest=[line("256 Nature",56,51,9),line("17(2):36-40.",92,74),
              line("Smith A (2011). A history of water.",108),line("Journal of Fish, 13:55.",123,74)]
        def check(a,b,channels=2):
            return columns._cross(trace([page(a),page(b,channels)]),1,0,a)
        self.assertEqual([rest[1]],check(top,rest)["tail"])
        self.assertFalse(check(top,rest,1))
        self.assertFalse(check(top,[rest[0],dict(rest[1],box=[52,82,415,93])]+rest[2:]))
        self.assertFalse(check(top,[dict(rest[0],text="New article")]+rest[1:]))
        self.assertFalse(check(top,[*rest[:2],dict(rest[2],text="another line"),rest[3]]))

    def test_scanned_tails_require_ink_and_unanimous_transcripts(self):
        s="김하늘 (2019). 비와 바람의 관계 분석. 자연연구, 15(2), pp. 11-34."
        u=dict(uid="middle",type="Text",box=[21,124,321,147],main_text=s,
               readings=[dict(ch=str(j),text=s)for j in range(3)])
        start=dict(u,uid="first",box=[21,88,321,111])
        end=dict(u,uid="last",box=[21,156,321,179])
        f=Flow(1,lambda n:page([]),read_units=lambda n:[start,u,end],
               scan_reader=lambda n,t:dict(box=t["box"],pixels=740))
        row=dict(page=1,uid=u["uid"],box=u["box"],title="비와 바람의 관계 분석. 자연연구",
                 raw=s,source="15(2)",pages="11-34")
        val=dict(title="비와 바람의 관계 분석",source="자연연구",volume="15",issue="2",pages="11-34")
        self.assertEqual(composite.NAMES[3],composite._scan(f,row,val)[0])
        self.assertFalse(composite._scan(f,row,dict(val,pages="11-35")))
        u["readings"][-1]["text"]="unrelated"
        self.assertFalse(composite._scan(f,row,val))
        u["readings"][-1]["text"]=s
        f.scan_reader=lambda n,t:None
        self.assertFalse(composite._scan(f,row,val))

