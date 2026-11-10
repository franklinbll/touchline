from backend.profiles import ProfileUpdate, read_profile, save_profile
from fastapi import APIRouter, Depends, Path, Query
from backend.auth import current_user, public_config
from backend.domain import UserPrediction
from backend.historical_data import CURRENT_SEASON
from backend import workflows

router = APIRouter(prefix='/api')


@router.get('/config')
def config():
    return public_config()


@router.get('/me')
def me(user=Depends(current_user)):
    return user


@router.get('/fixtures')
def fixtures(user=Depends(current_user), season: int = Query(CURRENT_SEASON,ge=2015,le=2100), matchweek: int | None = Query(None,ge=1,le=38)):
    return workflows.list_fixtures(user['id'],season,matchweek)


@router.put('/fixtures/{match_id}/prediction')
def submit_prediction(body: UserPrediction, match_id: int = Path(gt=0,le=9223372036854775807), user=Depends(current_user)):
    return workflows.submit(user['id'],match_id,body)


@router.post('/fixtures/{match_id}/reveal')
def reveal_model(match_id: int = Path(gt=0,le=9223372036854775807), user=Depends(current_user)):
    return workflows.reveal(user['id'],match_id)


@router.get('/fixtures/{match_id}/model')
def model(match_id: int = Path(gt=0,le=9223372036854775807), user=Depends(current_user)):
    return workflows.read_model(user['id'],match_id)


@router.get('/performance')
def performance(user=Depends(current_user), season: int = Query(CURRENT_SEASON,ge=2015,le=2100)):
    return workflows.performance(user['id'],season)

@router.get('/profile')
def profile(user=Depends(current_user)):
    return read_profile(user['id'])


@router.put('/profile')
def update_profile(body: ProfileUpdate, user=Depends(current_user)):
    return save_profile(user['id'], body)
