import {describe,it,expect,vi} from 'vitest'
import {render,screen} from '@testing-library/react'
import {MemoryRouter} from 'react-router-dom'
import {Button,EmptyState,ThemeRow} from '../src/components/ui'
import {applyTheme} from '../src/lib/telegram'
import {profilePayload} from '../src/features/profile/Profile'

describe('BirthdAI components',()=>{
 it('blocks duplicate submission during request',()=>{const save=vi.fn();render(<Button busy onClick={save}>Сохранить</Button>);expect(screen.getByRole('button')).toBeDisabled()})
 it('has a real empty state without a fake wish',()=>{render(<EmptyState/>);expect(screen.getByText('Пока нет пожеланий')).toBeInTheDocument();expect(screen.queryByText('150 BYN')).not.toBeInTheDocument()})
 it('applies explicit and Telegram dark theme',()=>{window.Telegram={WebApp:{initData:'',ready:vi.fn(),colorScheme:'dark'}};applyTheme('auto');expect(document.documentElement.dataset.theme).toBe('dark');applyTheme('light');expect(document.documentElement.dataset.theme).toBe('light')})
 it('keeps absent birthday year null including February 29',()=>{expect(profilePayload({first_name:'Анна',last_name:'Примерова',birthday:'29.02'})).toEqual({first_name:'Анна',last_name:'Примерова',birth_day:29,birth_month:2,birth_year:null})})
 it('offers only a theme preference in browser storage',()=>{render(<MemoryRouter><ThemeRow/></MemoryRouter>);expect(screen.getByRole('combobox')).toBeInTheDocument();expect(localStorage.getItem('access_token')).toBeNull()})
})
