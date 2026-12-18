import asyncio
import json
from unittest.mock import AsyncMock

from control_fixture import ControlFixture


class LiveCatalogTest(ControlFixture):
    async def setup_sales(self, sources=None):
        await self.call("configure", accounts=["*"],policy={"dm_mode":"all"})
        await self.call("link_catalog",accounts=["*"],catalog="shop")
        self.spec={"kind":"hermes","tool":"shop_info","args":{"sku":"A"},"match":{"sku":"A"},
                   "fields":{"stock":"qty","cost":"unit_price"}}
        await self.call("save_product",product_id="shop/1",product={
            "name":"Tas","stock":5,"cost":26000,"pricing":{"add":10000},
            "sources":sources if sources is not None else {"shop":self.spec}})
        await self.call("set_pricing",accounts=["other"],catalog="shop",pricing={"add":20000})
        await self.call("set_sales",accounts=["*"],sales_scope="dm",product_ids=["*"])

    def facts(self):
        return [json.loads(c.kwargs['input'][0]['text']).get('sales') for c in self.model.await_args_list]

    async def test_hermes_lookup_shared_but_not_prices(self):
        await self.setup_sales()
        import threading
        calls=[]
        def dispatch(tool,args):
            calls.append((tool,args))
            threading.Event().wait(.04)
            return json.dumps([{"sku":"A","qty":2,"unit_price":30000,"private":"Never disclose"}])
        self.service.customers.sources.dispatch=dispatch
        await self.receive('msg0','Halo')
        self.assertEqual(calls,[])
        self.model.reset_mock()
        for name in ('shop','other'):
            self.service.on_event(self.event('q','Tas ready?',account=name))
        await asyncio.gather(*list(self.service.jobs))
        self.assertEqual(calls,[('shop_info',{'sku':'A'})])
        items=[data['products'][0] for data in self.facts()]
        self.assertEqual(sorted(item['price'] for item in items),[40000,50000])
        self.assertEqual([item['stock'] for item in items],[2,2])
        self.assertNotRegex(str(self.model.await_args_list),'Never disclose|shop_info|30000')
        item=(await self.call('products'))['shop/1']
        self.assertEqual(item['provenance']['stock']['source'],'shop')

    async def test_unavailable_does_not_reuse_old_stock_or_price(self):
        await self.setup_sales()
        await self.receive('msg','Tas ready?')
        sales=self.facts()[0]
        self.assertNotIn('stock',sales['products'][0])
        self.assertNotIn('price',sales['products'][0])
        self.assertEqual(sales['products'][0]['availability'],'unverified')
        self.assertNotIn('shop_info',str(self.model.await_args))

    async def test_source_conflict_requires_preferred_source(self):
        await self.setup_sales()
        await self.call('save_product',product_id='shop/1',product={'sources':{'one':self.spec,'two':self.spec}})
        self.service.customers.sources.reader=AsyncMock(return_value={'stock':4,'cost':10000})
        await self.receive('q','Tas?')
        self.assertEqual(self.facts()[0]['products'][0]['availability'],'unverified')
        await self.call('save_product',product_id='shop/1',product={'primary_sources':{'stock':'one','cost':'two'}})
        await self.receive('q2','Tas?')
        self.assertEqual(self.facts()[1]['products'][0]['price'],20000)

    async def test_background_refresh_and_disabled_live_query(self):
        await self.setup_sales()
        await self.call('save_product',product_id='shop/1',product={
            'sources':{'shop':{**self.spec,'interval_seconds':600,'live':False}}})
        sources=self.service.customers.sources
        sources.reader=AsyncMock(return_value={'stock':7,'cost':15000})
        await sources.due(self.service.accounts)
        await sources.due(self.service.accounts)
        await self.receive('q','Tas?')
        self.assertEqual(sources.reader.await_count,1)
        self.assertEqual(self.facts()[0]['products'][0]['stock'],7)

    async def test_manual_change_during_fetch_wins(self):
        await self.setup_sales()
        async def slow(*args,**kwargs):
            await self.call('save_product',product_id='shop/1',product={'stock':1,'sources':{}})
            self.service.on_event(self.event('m','Aku balas.',from_me=True,manual_outbound=True))
            return {'stock':22,'cost':50000}
        self.service.customers.sources.reader=slow
        await self.receive('msg','Tas?')
        self.assertEqual(self.sent,[])
        self.assertEqual((await self.call('products'))['shop/1']['stock'],1)

    async def test_telegram_menu_serialized_and_partial_is_unknown(self):
        await self.setup_sales()
        s=self.service.customers.sources
        running=[]
        async def menu(spec,**opts):
            self.assertFalse(running)
            running.append(1)
            try:
                await asyncio.sleep(.01)
                raise ValueError('Only part of this menu could be checked')
            finally:
                running.pop()
        s.reader=menu
        for key in ('1','2'):
            await self.call('save_product',product_id='shop/'+key,product={
                'name':'Tas', 'sources':{'seller':{'kind':'telegram','query':key,'fields':{'stock':'stock'}}}})
        await self.receive('q','Tas?')
        self.assertEqual([x['availability'] for x in self.facts()[0]['products']],['unverified','unverified'])

    async def test_changed_feed_and_missing_facts_are_not_reused(self):
        await self.setup_sales({'shop':{'kind':'hermes','interval_seconds':600,
                                        'tool':'old','fields':{'stock':'qty'}}})
        sources=self.service.customers.sources
        sources.reader=AsyncMock(side_effect=[{'stock':7},{'stock':3}])
        await sources.due(self.service.accounts)
        await self.call('save_product',product_id='shop/1',product={
            'sources':{'shop':{**self.spec,'interval_seconds':600,'tool':'new'}}})
        await sources.due(self.service.accounts)
        item=(await self.call('products'))['shop/1']
        self.assertEqual(item['stock'],3)
        self.assertIn('cost',item['unverified_fields'])

    async def test_unrelated_attachment_does_not_query_entire_catalogue(self):
        await self.setup_sales()
        sources=self.service.customers.sources
        sources.reader=AsyncMock(return_value={'stock':7,'cost':10000})
        await self.service.customers.refresh(self.event('m',''),self.a,'')
        sources.reader.assert_not_called()
