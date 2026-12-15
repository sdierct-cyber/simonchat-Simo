import unittest, os
from unittest.mock import patch
from . import cost881 as m

class Costs(unittest.TestCase):
    def setUp(self):
        m._cache=None
        self.now=1780272000
        self.data=dict(generated_at='2026-06-01T00:00:00Z',month_to_date_usage='6.001')
        p=patch.dict(os.environ,SIMO_NON_DO_FIXED_UPPER_CENTS881='3400')
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(setattr,m,'_cache',None)

    def cost(self,fixed=4000,anchor=4000,age=0):
        return m.reconcile(dict(fixed_cents=fixed),dict(fixed_cents=anchor),self.now+age,lambda:self.data)

    def test_round(self): self.assertEqual(self.cost(),4001)
    def test_floor(self): self.assertEqual(self.cost(4500),4500)
    def test_anchor(self): self.assertEqual(self.cost(anchor=4700),4700)
    def test_low(self): self.assertRaises(ValueError,self.cost,600)
    def test_old(self): self.assertRaises(ValueError,self.cost,age=86401)
    def test_future(self): self.assertRaises(ValueError,self.cost,age=-1)
    def test_missing(self):
        del os.environ['SIMO_NON_DO_FIXED_UPPER_CENTS881']
        with self.assertRaisesRegex(m.CostHold, "missing_non-do_bound"):
            self.cost()
    def test_bad(self):
        for x in ['-1','NaN','1e2','']:
            self.data['month_to_date_usage']=x
            self.assertRaises(ValueError,self.cost)
    def test_refresh(self):
        self.cost()
        self.data=dict(self.data,month_to_date_usage='10')
        self.assertEqual(self.cost(age=899),4001)
        self.assertEqual(self.cost(age=900),4400)
