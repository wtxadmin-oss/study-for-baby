"""Guardian recommendations point exclusively to eligible existing releases."""
from test_main import database, HEADERS
from test_family import guardian_learner
from uuid import uuid4


def test_approved_alternate_illustration(database):
    a, learner = guardian_learner(database)
    b, sibling = guardian_learner(database)
    root = "/api/family/learners/" + learner
    other = "/api/family/learners/" + sibling
    target = next(x for x in a.get("/api/studio/knowledge/entries", headers=HEADERS).json()['entries']
                  if x['kind']=='competency')
    template = next(x["draft"] for x in a.get("/api/studio/templates", headers=HEADERS).json()
                    if x["course_id"]=="my-colors")

    def publish(slug, asset, version=0):
        import copy
        draft=copy.deepcopy(template)
        draft['title']=slug
        activity=draft['activities']['picture']
        choices=activity['options']
        answer=next(x for x in choices if x['id']==activity['correct_option_id'])
        answer['asset_id']=asset
        answer['label']='红色方形' if asset=='red-square' else '红色圆形'
        draft['workflow']=[{**activity,'id':'w-example','kind':'picture','competency_id':target['id']}]
        preview=a.post('/api/studio/preview',headers=HEADERS,json={
            'course_id':slug,'expected_version':version,'draft':draft})
        assert preview.status_code==200,preview.text
        pub=a.post('/api/studio/publish',headers=HEADERS,json={'preview_token':preview.json()['preview_token']})
        assert pub.status_code==200,pub.text
        return pub.json()['version']

    publish('qa-original','red-circle')
    publish('qa-copy','red-circle')
    publish('qa-other-example','red-square')
    assert a.get(root+'/progress').json()['alternate_practice']==[]
    room=a.post(root+'/classrooms',json={'course_id':'qa-original'}).json()
    assert a.get(root+'/progress').json()['alternate_practice']==[]
    sid=room['session_id']
    result=a.post('/api/classrooms/'+sid+'/events',json={
        'event_id':str(uuid4()),'activity_id':'w-example','kind':'picture','choice':'blue'})
    assert result.status_code==200,result.text
    assert result.json()['phase']=='done'
    cards=a.get(root+'/progress').json()['alternate_practice']
    assert len(cards)==1 and cards[0]['course_id']=='qa-other-example',cards
    card=cards[0]
    assert set(card)=={'course_id','version','title','competency_id','term'}
    request={k:card[k] for k in ('course_id','version','competency_id')}
    assert b.get(other+'/progress').json()['alternate_practice']==[]
    assert b.post(root+'/alternate-practice',json=request).status_code==404
    assert b.post(other+'/alternate-practice',json=request).status_code==409
    assert a.post(root+'/alternate-practice',json={**request,'course_id':'qa-copy'}).status_code==409
    # A stale card or paused release cannot open a substituted version.
    publish('qa-other-example','red-square',version=card['version'])
    assert a.post(root+'/alternate-practice',json=request).status_code==409
    card=a.get(root+'/progress').json()['alternate_practice'][0]
    request['version']=card['version']
    with database.transaction() as db:
        db.execute("UPDATE active_courses SET paused=true WHERE course_id='qa-other-example'")
    assert a.post(root+'/alternate-practice',json=request).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE active_courses SET paused=false WHERE course_id='qa-other-example'")
        db.execute("UPDATE knowledge_entries SET status='rejected' WHERE id=%s",(target['id'],))
    assert a.get(root+'/progress').json()['alternate_practice']==[]
    assert a.post(root+'/alternate-practice',json=request).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE knowledge_entries SET status='approved' WHERE id=%s",(target['id'],))
    started=a.post(root+'/alternate-practice',json=request)
    assert started.status_code==201,started.text
    assert started.json()['course']['version']==request['version']
    # The practice is a normal classroom, not an early scheduled retake.
    assert 'review_guidance' not in started.json()
    assert 'correct_option_id' not in started.json()['activity']
    assert a.get(root+'/progress').json()['alternate_practice']==[]
    assert a.post(root+'/alternate-practice',json=request).status_code==409
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM learner_reviews WHERE retake_session_id IS NOT NULL").fetchone()['n']==0
        assert db.execute("SELECT count(*) AS n FROM classroom_events").fetchone()['n']==1
